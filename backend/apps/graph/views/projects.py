"""
@c3:component
name: Project Lifecycle API
container: Backend
technology: Python / Django REST Framework
description: |
  - Owns a project as an object: lists the ones a user has, renames one, deletes one
  - Creates one from an uploaded zip of a .seeforce folder
  - Holds no opinion on the snapshot's contents, which arrive whole and are replaced whole
  - Serves the stored catalogue with the review commit collapsed to a boolean, so the SHA stays here
  - Carries no drift verdict on that catalogue, since none is stored and a stale one would mislead
short_desc: Lists, creates, renames and deletes projects
uses:
- Database/Database: "reads and writes the ProjectMap rows a user owns"
- Bundle Ingest: "hands it the uploaded zip to decode and turn into a ProjectMap"
"""

from rest_framework import status, viewsets
from rest_framework.response import Response

from ..bundle import BundleError, bundle_project_id, ingest_bundle, read_bundle_from_zip
from ..models import ProjectMap
from ..serializers import ProjectMapSerializer, ProjectMapUploadSerializer
from ._permissions import IsAuthenticatedOrReturn401, IsOwner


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
