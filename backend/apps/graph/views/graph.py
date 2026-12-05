"""
@c3:component
name: Edit API
container: Backend
description: |
  - Saves user edits on a project map:
    - Node description overlays
    - Edge label overlays
    - Lexicon entries
  - Serves project CRUD
  - Creates a project from an uploaded zip of a .seeforce folder
  - Serves the rendered graph for a given C4 level
  - Serves the stored feature catalogue on the project payload
short_desc: Saves user edits and serves projects, graph views and features
uses:
- Database/Database: "reads and writes ProjectMap, NodeOverlay, EdgeOverlay, and LexiconEntry rows"
- Bundle Ingest: "hands it the uploaded zip to decode and turn into a ProjectMap"
- Graph transformer: "converts the requested project's workspace.json into ReactFlow nodes/edges for the view endpoint"
"""


from rest_framework import status, viewsets
from rest_framework.decorators import api_view
from rest_framework.response import Response

from ..bundle import BundleError, bundle_project_id, ingest_bundle, read_bundle_from_zip
from ..models import EdgeOverlay, NodeOverlay, ProjectMap
from ..serializers import (
    EdgeOverlaySerializer,
    NodeOverlaySerializer,
    ProjectMapSerializer,
    ProjectMapUploadSerializer,
)
from ..transformers import overlay_maps, to_react_flow
from ._permissions import (
    IsAuthenticatedOrReturn401,
    IsOwner,
    _require_access,
    _require_auth,
    _require_owner,
)


def _bundle_name(given: str | None, files: dict) -> str:
    """The name to store: the uploader's, else the one workspace.json carries, else a placeholder."""
    from_workspace = files["workspace.json"].get("name")
    name = given or (from_workspace if isinstance(from_workspace, str) else "") or "Untitled project"
    return name.strip()[:255]


class ProjectMapViewSet(viewsets.ModelViewSet):
    permission_classes = [IsAuthenticatedOrReturn401, IsOwner]
    lookup_value_regex = r"\d+"
    http_method_names = ["get", "post", "patch", "delete", "head", "options"]

    def handle_exception(self, exc):
        from rest_framework.exceptions import NotAuthenticated
        if isinstance(exc, NotAuthenticated):
            return Response(status=status.HTTP_401_UNAUTHORIZED)
        return super().handle_exception(exc)

    def get_queryset(self):
        if self.action == "list":
            return ProjectMap.objects.filter(owner=self.request.user).order_by("-updated_at")
        return ProjectMap.objects.all()

    def list(self, request, *args, **kwargs):
        pms = self.get_queryset()
        return Response([
            {"id": pm.id, "name": pm.name, "project_id": pm.project_id,
             "updated_at": pm.updated_at, "last_synced_at": pm.last_synced_at}
            for pm in pms
        ])

    def create(self, request, *args, **kwargs):
        """Ingest a zipped .seeforce folder, the same bundle the GitHub import reads out of a repo."""
        ser = ProjectMapUploadSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        try:
            files = read_bundle_from_zip(ser.validated_data["bundle"])
        except BundleError as exc:
            return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)

        project_id = bundle_project_id(files)
        clash = ProjectMap.objects.filter(project_id__iexact=project_id).first() if project_id else None
        # NOTE: a project.json id travels with a fork, so it may only re-ingest this user's own unlinked project.
        if clash and (clash.owner_id != request.user.id or clash.github_repo):
            return Response(
                {"error": "That project_id already belongs to another project."},
                status=status.HTTP_409_CONFLICT,
            )

        pm, created = ingest_bundle(
            files,
            name=_bundle_name(ser.validated_data.get("name"), files),
            owner=request.user,
            project_id=project_id,
        )
        return Response(
            {"id": pm.id, "name": pm.name, "created_at": pm.created_at},
            status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )

    def retrieve(self, request, *args, **kwargs):
        pm = self.get_object()
        return Response(ProjectMapSerializer(pm).data)

    def partial_update(self, request, *args, **kwargs):
        pm = self.get_object()
        name = request.data.get("name", "").strip()
        if not name:
            return Response({"name": "This field is required."}, status=status.HTTP_400_BAD_REQUEST)
        pm.name = name
        pm.save(update_fields=["name", "updated_at"])
        return Response({"id": pm.id, "name": pm.name, "updated_at": pm.updated_at})

    def destroy(self, request, *args, **kwargs):
        pm = self.get_object()
        pm.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


@api_view(["GET"])
def project_map_view(request, project_map_id, level):
    if err := _require_auth(request):
        return err
    try:
        pm = ProjectMap.objects.get(id=project_map_id)
    except ProjectMap.DoesNotExist:
        return Response(status=status.HTTP_404_NOT_FOUND)
    if err := _require_access(request, pm):
        return err

    system = request.query_params.get("system")
    container = request.query_params.get("container")

    node_overlay, edge_overlay = overlay_maps(pm)

    result = to_react_flow(
        pm.source_json,
        level=level,
        system=system,
        container=container,
        node_overlay=node_overlay,
        edge_overlay=edge_overlay,
    )
    return Response(result)


@api_view(["POST"])
def upsert_node_overlay(request, project_map_id):
    if err := _require_auth(request):
        return err
    try:
        pm = ProjectMap.objects.get(id=project_map_id)
    except ProjectMap.DoesNotExist:
        return Response(status=status.HTTP_404_NOT_FOUND)
    if err := _require_owner(request, pm):
        return err

    ser = NodeOverlaySerializer(data=request.data)
    if not ser.is_valid():
        return Response(ser.errors, status=status.HTTP_400_BAD_REQUEST)

    d = ser.validated_data
    obj, _ = NodeOverlay.objects.get_or_create(
        project_map=pm,
        node_type=d["node_type"],
        system_name=d["system_name"],
        container_name=d["container_name"],
        node_name=d["node_name"],
    )
    obj.display_name = d["display_name"]
    obj.description = d["description"]
    obj.tags = d["tags"]
    obj.save()
    return Response({"ok": True})


@api_view(["POST"])
def upsert_edge_overlay(request, project_map_id):
    if err := _require_auth(request):
        return err
    try:
        pm = ProjectMap.objects.get(id=project_map_id)
    except ProjectMap.DoesNotExist:
        return Response(status=status.HTTP_404_NOT_FOUND)
    if err := _require_owner(request, pm):
        return err

    ser = EdgeOverlaySerializer(data=request.data)
    if not ser.is_valid():
        return Response(ser.errors, status=status.HTTP_400_BAD_REQUEST)

    d = ser.validated_data
    obj, _ = EdgeOverlay.objects.get_or_create(project_map=pm, edge_id=d["edge_id"])
    obj.label = d["label"]
    obj.save()
    return Response({"ok": True})


@api_view(["GET"])
def project_tags(request, project_map_id):
    if err := _require_auth(request):
        return err
    try:
        pm = ProjectMap.objects.get(id=project_map_id)
    except ProjectMap.DoesNotExist:
        return Response(status=status.HTTP_404_NOT_FOUND)
    if err := _require_access(request, pm):
        return err

    all_tags: set[str] = set()
    for ov in NodeOverlay.objects.filter(project_map=pm):
        all_tags.update(ov.tags or [])
    return Response({"tags": sorted(all_tags)})
