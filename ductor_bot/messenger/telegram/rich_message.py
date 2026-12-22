"""Plain-text rendering for Telegram "rich messages".

Bot API 9.x can deliver channel posts as `rich_message` blocks instead of a
plain `text` / `caption` string. Such updates carry no `Message.text` at all,
so any consumer that only looks at the text fields silently drops them.

`rich_message_to_text` flattens the block tree into Markdown-ish text that the
orchestrator can hand to the provider CLI like any other user message.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from aiogram.types import Message

# Limit the cost of flattening an untrusted forwarded block tree. Quotes and
# style markers can expand the final text beyond the original payload size.
_MAX_DEPTH = 32
_MAX_NODES = 4096
_MAX_CHARS = 64 * 1024

_BOLD = "bold"
_ITALIC = "italic"
_CODE = "code"
_PRE = "pre"
_BLOCKQUOTE = "blockquote"

_TEXT_CONTAINER_TYPES = (
    _BOLD,
    _ITALIC,
    _CODE,
    _PRE,
    _BLOCKQUOTE,
    "spoiler",
    "strikethrough",
    "underline",
    "subscript",
    "superscript",
    "marked",
)


def rich_message_to_text(message: Message) -> str | None:
    """Return *message*'s rich content as Markdown-ish text.

    Returns ``None`` when the message carries no rich content, so callers can
    keep their existing "nothing to process" branch.
    """
    rich = getattr(message, "rich_message", None)
    if rich is None:
        return None

    blocks = _field(rich, "blocks")
    if not isinstance(blocks, (list, tuple)) or not blocks or not _valid_tree(blocks):
        return None
    text = _blocks_to_text(blocks)
    return text if text and len(text) <= _MAX_CHARS else None


def _field(node: Any, name: str) -> Any:
    """Read attribute *name* from an aiogram model or a plain mapping."""
    if isinstance(node, dict):
        return node.get(name)
    return getattr(node, name, None)


def _children(node: Any) -> list[Any]:
    """Check fields the renderer will traverse, including optional inline text."""
    children = []
    for field in ("blocks", "items", "text", "label", "expression", "emoji", "alternative_text"):
        value = _field(node, field)
        if value is None:
            continue
        if field in ("blocks", "items") and not isinstance(value, (list, tuple)):
            raise ValueError("Invalid rich message collection")
        if field in ("emoji", "alternative_text") and not isinstance(value, str):
            raise ValueError("Invalid rich message emoji")
        children.append(value)
    return children


def _valid_tree(blocks: list[Any] | tuple[Any, ...]) -> bool:
    """Bound nesting, total node count and text before recursive formatting."""
    pending: list[tuple[Any, int]] = [(blocks, 0)]
    remaining = _MAX_NODES
    chars = 0
    while pending:
        node, depth = pending.pop()
        remaining -= 1
        if depth > _MAX_DEPTH:
            return False
        if isinstance(node, str):
            chars += len(node)
            if chars > _MAX_CHARS:
                return False
            continue
        try:
            children = node if isinstance(node, (list, tuple)) else _children(node)
        except ValueError:
            return False
        if len(children) + len(pending) > remaining:
            return False
        pending.extend((child, depth + 1) for child in children)
    return True


def _block_to_text(block: Any) -> str:
    """Render a single rich block (heading, paragraph, list, ...)."""
    kind = _field(block, "type")

    if kind == "divider":
        return "---"
    if kind in ("list", "ordered_list"):
        items = _field(block, "items") or []
        return "\n".join(_list_item_to_text(item) for item in items)
    if kind == "section_heading":
        size = _field(block, "size") or 3
        try:
            level = max(1, min(6, int(size) - 1))
        except (TypeError, ValueError, OverflowError):
            level = 3
        return f"{'#' * level} {_text_to_markdown(_field(block, 'text'))}".rstrip()
    if kind == "block_quotation":
        body = _blocks_to_text(_field(block, "blocks"))
        return _quote(body)

    # paragraph, footer, details summary, ...: render the text payload.
    return _text_to_markdown(_field(block, "text"))


def _list_item_to_text(item: Any) -> str:
    """Render one list item, keeping nested blocks under the bullet."""
    body = _blocks_to_text(_field(item, "blocks"))
    if not body:
        body = _text_to_markdown(_field(item, "text"))
    label = _field(item, "label")
    if label:
        body = f"{_text_to_markdown(label)} {body}".strip()
    return f"- {body}".rstrip()


def _blocks_to_text(blocks: Any) -> str:
    """Render a nested block list."""
    if not blocks:
        return ""
    rendered = [_block_to_text(block) for block in blocks]
    return "\n\n".join(part for part in rendered if part)


def _text_to_markdown(node: Any) -> str:
    """Recursively render rich text nodes (str, list or styled entity)."""
    if node is None:
        return ""
    if isinstance(node, str):
        return node
    if isinstance(node, (list, tuple)):
        return "".join(_text_to_markdown(item) for item in node)

    kind = _field(node, "type")
    if kind in ("hashtag", "custom_emoji", "emoji"):
        value = _field(node, "emoji") or _field(node, "alternative_text") or _field(node, "text")
        return value if isinstance(value, str) else ""
    return _apply_text_style(kind, _node_body(node))


def _node_body(node: Any) -> str:
    """Render the payload carried by a styled text node."""
    kind = _field(node, "type")
    inner = _field(node, "text")
    if inner is None and kind == "mathematical_expression":
        inner = _field(node, "expression")
    rendered = _text_to_markdown(inner)
    if not rendered and kind in _TEXT_CONTAINER_TYPES:
        rendered = _blocks_to_text(_field(node, "blocks"))
    return rendered


def _apply_text_style(kind: Any, rendered: str) -> str:
    """Wrap *rendered* text in the Markdown marker of its node type."""
    if kind == _BOLD:
        return f"**{rendered}**"
    if kind == _ITALIC:
        return f"*{rendered}*"
    if kind == _CODE:
        return f"`{rendered}`"
    if kind == _PRE:
        return f"\n```\n{rendered}\n```\n"
    if kind == _BLOCKQUOTE:
        return _quote(rendered)
    return rendered


def _quote(text: str) -> str:
    """Render *text* as a Markdown block quote."""
    if not text:
        return ""
    return "\n".join(f"> {line}" if line else ">" for line in text.splitlines())
