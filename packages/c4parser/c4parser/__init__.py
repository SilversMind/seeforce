"""
@c2:container
name: Annotation Parser
system: SeeForce
technology: Python
description: |
  - Parses @c1/@c2/@c3/@lexicon annotations from a repo's source files
  - Assembles them into workspace.json
  - Compares workspace snapshots and checks the feature catalogue
  - Extracts static import facts and entry points from source files
  - Ships as the standalone seeforce-c4parser package
short_desc: Parses C4 annotations from source files into workspace.json
"""
from .builder import (
    build,
    edge_label,
    find_empty_containers,
    find_long_short_descriptions,
    find_orphans,
    find_round_trips,
    find_unclaimed_directories,
    find_unreadable_descriptions,
    merge_flows,
    merge_labels,
    split_flows,
)
from .capabilities import (
    changed_capabilities,
    count_capabilities,
    diff_capabilities,
    parse_capabilities,
)
from .delta import (
    Delta,
    broken_features,
    diff,
    flatten,
    render_broken_features,
    render_markdown,
)
from .exceptions import C4ParseError, C4ValidationError
from .exporter import export_workspace
from .features import (
    Catalogue,
    Category,
    Feature,
    dump_catalogue,
    element_index,
    load_catalogue,
    review_flags,
)
from .scanner import (
    DEFAULT_EXTENSIONS,
    count_lines,
    format_description,
    keep_source_paths,
    parse_c4ignore,
    scan,
)
from .types import C4Component, C4Container, C4Element, C4System
from .weigh import apply_weights, weigh_workspace

__all__ = [
    "DEFAULT_EXTENSIONS",
    "C4Component",
    "C4Container",
    "C4Element",
    "C4ParseError",
    "C4System",
    "C4ValidationError",
    "Catalogue",
    "Category",
    "Delta",
    "Feature",
    "apply_weights",
    "broken_features",
    "build",
    "changed_capabilities",
    "count_capabilities",
    "count_lines",
    "diff",
    "diff_capabilities",
    "dump_catalogue",
    "edge_label",
    "element_index",
    "export_workspace",
    "find_empty_containers",
    "find_long_short_descriptions",
    "find_orphans",
    "find_round_trips",
    "find_unclaimed_directories",
    "find_unreadable_descriptions",
    "flatten",
    "format_description",
    "keep_source_paths",
    "load_catalogue",
    "merge_flows",
    "merge_labels",
    "parse_c4ignore",
    "parse_capabilities",
    "render_broken_features",
    "render_markdown",
    "review_flags",
    "scan",
    "split_flows",
    "weigh_workspace",
]
