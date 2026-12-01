"""Factory build helpers: generators that emit finished artifacts.

``single_file_tool`` is the executable half of the Single-File Tool skill
(``app/factory/standards/skills/single_file_tool.md``): it renders a spec plus
content data into ONE self-contained HTML document and lints that document
against every gate in the skill contract.
"""

from .single_file_tool import (
    FEATURES,
    FEATURE_ORDER,
    MIN_CONTENT_LEAK,
    SECTION_ORDER,
    Finding,
    TabSpec,
    Tokens,
    ToolSpec,
    ToolSpecError,
    lint_single_file_tool,
    load_data,
    load_spec,
    main,
    render_single_file_tool,
    spec_from_dict,
)

__all__ = [
    "FEATURES",
    "FEATURE_ORDER",
    "MIN_CONTENT_LEAK",
    "SECTION_ORDER",
    "Finding",
    "TabSpec",
    "Tokens",
    "ToolSpec",
    "ToolSpecError",
    "lint_single_file_tool",
    "load_data",
    "load_spec",
    "main",
    "render_single_file_tool",
    "spec_from_dict",
]
