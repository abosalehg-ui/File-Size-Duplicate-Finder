"""محرك البحث النقي — بلا أي اعتماد على Qt."""

from .cancel import CancelToken, OperationCancelled
from .cache import HashCache
from .fileinfo import FileInfo
from .formats import format_bytes
from .grouping import drop_hardlinks, group_by_size, reclaimable
from .hashing import compute_full_hash, compute_partial_hash, refine_groups_by_hash
from .scan import DEFAULT_EXCLUDE_DIRS, scan_folder
from .search import SearchOptions, SearchResult, find_duplicates

__all__ = [
    "CancelToken",
    "OperationCancelled",
    "HashCache",
    "FileInfo",
    "format_bytes",
    "drop_hardlinks",
    "group_by_size",
    "reclaimable",
    "compute_full_hash",
    "compute_partial_hash",
    "refine_groups_by_hash",
    "DEFAULT_EXCLUDE_DIRS",
    "scan_folder",
    "SearchOptions",
    "SearchResult",
    "find_duplicates",
]
