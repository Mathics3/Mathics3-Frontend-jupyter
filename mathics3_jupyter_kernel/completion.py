# -*- coding: utf-8 -*-
"""
IntelliSense, symbol autocompletion, signature inspection, and multi-line
completeness checking for the Mathics3 Jupyter Kernel.
"""

import builtins as py_builtins
import html
import re
from typing import Any, Dict, List, Optional, Tuple

from mathics.core.load_builtin import (
    builtins_by_module,
    builtins_dict,
    import_and_load_builtins,
    mathics3_builtins_modules,
)
from mathics.core.symbols import strip_context
from mathics.eval.pymathics import pymathics_builtins_by_module, pymathics_modules

PRIORITY_SYMBOLS = {
    "Integrate",
    "NIntegrate",
    "ContourIntegrate",
    "D",
    "Derivative",
    "Limit",
    "Series",
    "PadeApproximant",
    "Residue",
    "Solve",
    "FindRoot",
    "DSolve",
    "Simplify",
    "FullSimplify",
    "Expand",
    "Factor",
    "Apart",
    "Together",
    "TrigReduce",
    "TrigExpand",
    "TrigFactor",
    "TrigToExp",
    "ExpToTrig",
    "LaplaceTransform",
    "InverseLaplaceTransform",
    "Plot",
    "Plot3D",
    "ListPlot",
    "ParametricPlot",
    "PolarPlot",
    "Table",
    "Map",
    "Apply",
    "Select",
    "Sin",
    "Cos",
    "Tan",
    "Cot",
    "Sec",
    "Csc",
    "ArcTan",
    "ArcSin",
    "ArcCos",
    "Sinh",
    "Cosh",
    "Tanh",
    "Exp",
    "Log",
    "Sqrt",
    "Gamma",
    "Zeta",
    "Pi",
    "E",
    "I",
    "Infinity",
    "N",
}


def _make_symbol_entry(
    name: str,
    summary: str,
    signatures: List[str],
    descriptions: List[str],
    is_function: bool,
    context: str,
    url: str = "",
) -> Dict[str, Any]:
    primary_sig = signatures[0] if signatures else name
    display_text = f"{primary_sig} — {summary}" if summary else primary_sig
    kind = (
        "magic" if context == "Magic" else ("function" if is_function else "variable")
    )
    return {
        "name": name,
        "summary": summary,
        "signatures": signatures,
        "primary_signature": primary_sig,
        "display_text": display_text,
        "descriptions": descriptions,
        "is_function": is_function,
        "kind": kind,
        "context": context,
        "url": url,
    }


MAGIC_ITEMS = [
    _make_symbol_entry(
        name="%python",
        summary="evaluates cell or statement as Python code with access to `session`",
        signatures=["%python <statement>"],
        descriptions=["Runs Python statements or expressions in the kernel namespace."],
        is_function=False,
        context="Magic",
    ),
    _make_symbol_entry(
        name="%py",
        summary="shorthand for %python cell magic",
        signatures=["%py <statement>"],
        descriptions=["Runs Python statements or expressions in the kernel namespace."],
        is_function=False,
        context="Magic",
    ),
    _make_symbol_entry(
        name="%pip",
        summary="runs pip package manager commands inside the kernel environment",
        signatures=["%pip install <pkg>", "%pip list", "%pip show <pkg>"],
        descriptions=[
            "Executes pip commands using the active kernel Python interpreter."
        ],
        is_function=False,
        context="Magic",
    ),
    _make_symbol_entry(
        name="%html",
        summary="renders raw HTML inside the Jupyter output area",
        signatures=["%html <markup>"],
        descriptions=["Displays HTML markup directly in the notebook output cell."],
        is_function=False,
        context="Magic",
    ),
]

_DT_PATTERN = re.compile(r"<dt>\s*'([A-Za-z$][A-Za-z0-9$]*)'\s*(\[[^\n<]*\])")
_URL_PATTERN = re.compile(r"<url>\s*(?::[^:]*:)?\s*(https?://[^\s<]+)\s*</url>")
_DD_PATTERN = re.compile(r"<dd>(.*?)(?=<dt>|</dl>|\Z)", re.DOTALL)
_TAG_CLEAN = re.compile(r"<[^>]+>")
_IDENT_RE = re.compile(r"^[A-Za-z$][A-Za-z0-9$]*$")
_TOKEN_BEFORE_CARET_RE = re.compile(r"(%[A-Za-z]*|[A-Za-z$_][A-Za-z0-9$_]*)$")

_SYSTEM_CATALOG_CACHE: Optional[List[Dict[str, Any]]] = None
_SYSTEM_MAP_CACHE: Dict[str, Dict[str, Any]] = {}
_SEEN_PYMATHICS_COUNT: int = -1


def _extract_builtin_item(
    full_name: str, builtin: Any, context_label: str
) -> Dict[str, Any]:
    short_name = strip_context(full_name)
    summary = getattr(builtin, "summary_text", "") or ""
    doc = getattr(builtin, "__doc__", "") or ""

    sigs: List[str] = []
    for match in _DT_PATTERN.finditer(doc):
        fn_name, raw_args = match.group(1), match.group(2)
        cleaned_args = _TAG_CLEAN.sub("", raw_args).replace("$", "").replace("'", "")
        sig_str = f"{fn_name}{cleaned_args}".strip()
        if sig_str not in sigs:
            sigs.append(sig_str)

    is_func = bool(sigs) or (f"'{short_name}'[" in doc)
    if not sigs and is_func:
        sigs = [f"{short_name}[...]"]

    urls = [m.group(1).strip() for m in _URL_PATTERN.finditer(doc)]
    primary_url = urls[0] if urls else ""

    descriptions: List[str] = []
    for dd_match in _DD_PATTERN.finditer(doc):
        raw_dd = dd_match.group(1).replace("\\\n", " ")
        clean_dd = " ".join(_TAG_CLEAN.sub("", raw_dd).replace("'", "`").split())
        if clean_dd:
            descriptions.append(clean_dd)

    return _make_symbol_entry(
        name=short_name,
        summary=summary,
        signatures=sigs[:6],
        descriptions=descriptions[:4],
        is_function=is_func,
        context=context_label,
        url=primary_url,
    )


def get_system_catalog() -> Tuple[List[Dict[str, Any]], Dict[str, Dict[str, Any]]]:
    """Return cached list and lookup map of all loaded Mathics3 & pymathics symbols."""
    global _SYSTEM_CATALOG_CACHE, _SYSTEM_MAP_CACHE, _SEEN_PYMATHICS_COUNT

    if _SYSTEM_CATALOG_CACHE is not None and _SEEN_PYMATHICS_COUNT == len(
        pymathics_modules
    ):
        return _SYSTEM_CATALOG_CACHE, _SYSTEM_MAP_CACHE

    if not mathics3_builtins_modules or not builtins_by_module:
        import_and_load_builtins()

    combined = builtins_dict(builtins_by_module)
    if pymathics_builtins_by_module:
        combined.update(builtins_dict(pymathics_builtins_by_module))

    items: List[Dict[str, Any]] = []
    sym_map: Dict[str, Dict[str, Any]] = {}
    for full_name, builtin in sorted(combined.items()):
        short_name = strip_context(full_name)
        if not short_name or short_name in sym_map or not _IDENT_RE.match(short_name):
            continue
        ctx = full_name.split("`")[0] if "`" in full_name else "System"
        entry = _extract_builtin_item(full_name, builtin, ctx)
        items.append(entry)
        sym_map[short_name] = entry

    for magic in MAGIC_ITEMS:
        sym_map[magic["name"]] = magic

    _SYSTEM_CATALOG_CACHE = items
    _SYSTEM_MAP_CACHE = sym_map
    _SEEN_PYMATHICS_COUNT = len(pymathics_modules)
    return items, sym_map


def collect_user_symbols(mathics3_engine: Any) -> List[Dict[str, Any]]:
    """Extract user-defined symbols and functions from `Global`* in the active session."""
    user_items: List[Dict[str, Any]] = []
    try:
        definitions = mathics3_engine.evaluation.definitions
        for full_user_sym, defn in sorted(definitions.user.items()):
            short_u = strip_context(full_user_sym)
            if short_u and short_u not in ("In", "Out") and _IDENT_RE.match(short_u):
                is_user_fn = bool(defn.downvalues or defn.subvalues)
                user_items.append(
                    _make_symbol_entry(
                        name=short_u,
                        summary="user-defined symbol in Global`",
                        signatures=[f"{short_u}[...]" if is_user_fn else short_u],
                        descriptions=["Defined in current Mathics3 notebook session."],
                        is_function=is_user_fn,
                        context="Global",
                    )
                )
    except Exception:
        pass
    return user_items


def extract_token_at_cursor(code: str, cursor_pos: int) -> Tuple[str, int, int]:
    """Return `(word, start_pos, end_pos)` for the symbol or `%magic` under `cursor_pos`."""
    cursor_pos = max(0, min(cursor_pos, len(code)))
    before = code[:cursor_pos]
    match = _TOKEN_BEFORE_CARET_RE.search(before)
    if not match:
        return "", cursor_pos, cursor_pos
    word = match.group(1)
    return word, cursor_pos - len(word), cursor_pos


def find_enclosing_function_call(code: str, cursor_pos: int) -> Optional[str]:
    """If the cursor is inside `Func[...]`, return `'Func'`."""
    cursor_pos = max(0, min(cursor_pos, len(code)))
    text = code[:cursor_pos]
    depth_square = 0
    depth_curly = 0
    depth_paren = 0
    for idx in range(len(text) - 1, -1, -1):
        ch = text[idx]
        if ch == "]":
            depth_square += 1
        elif ch == "}":
            depth_curly += 1
        elif ch == ")":
            depth_paren += 1
        elif ch == "{" and depth_curly > 0:
            depth_curly -= 1
        elif ch == "(" and depth_paren > 0:
            depth_paren -= 1
        elif ch == "[":
            if depth_square > 0:
                depth_square -= 1
            else:
                before_bracket = text[:idx]
                fn_match = re.search(r"([A-Za-z$][A-Za-z0-9$]*)\s*$", before_bracket)
                if fn_match:
                    return fn_match.group(1)
                return None
    return None


def compute_completions(
    code: str,
    cursor_pos: int,
    mathics3_engine: Any,
    python_namespace: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Build Jupyter `complete_reply` dictionary with ranked matches and type metadata."""
    word, start_pos, end_pos = extract_token_at_cursor(code, cursor_pos)

    # Check if we are inside a %python / %py magic cell
    stripped = code.lstrip()
    if re.match(r"^%py(?:thon)?\b", stripped) and not word.startswith("%"):
        py_names = set(dir(py_builtins)) | {"session"}
        if python_namespace:
            py_names |= set(python_namespace.keys())
        w_low = word.lower()
        matches = sorted(
            [
                n
                for n in py_names
                if not n.startswith("_") and n.lower().startswith(w_low)
            ]
        )
        return {
            "matches": matches[:60],
            "cursor_start": start_pos,
            "cursor_end": end_pos,
            "metadata": {
                "_jupyter_types_experimental": [
                    {
                        "text": m,
                        "type": (
                            "function"
                            if callable((python_namespace or {}).get(m))
                            else "variable"
                        ),
                    }
                    for m in matches[:60]
                ]
            },
            "status": "ok",
        }

    system_items, sym_map = get_system_catalog()
    user_items = collect_user_symbols(mathics3_engine)

    seen = set()
    pool: List[Dict[str, Any]] = []
    if word.startswith("%"):
        pool.extend(MAGIC_ITEMS)
    else:
        for item in user_items + system_items:
            if item["name"] not in seen:
                seen.add(item["name"])
                pool.append(item)

    if not word:
        ranked = sorted(
            [item for item in pool if item["name"] in PRIORITY_SYMBOLS],
            key=lambda x: x["name"],
        )[:20]
    else:
        w_low = word.lower()

        def match_tier(item: Dict[str, Any]) -> int:
            name = item["name"]
            if name.startswith(word):
                return 0
            if name.lower().startswith(w_low):
                return 1
            if len(word) >= 2 and w_low in name.lower():
                return 2
            return 3

        candidates = [item for item in pool if match_tier(item) < 3]
        candidates.sort(
            key=lambda item: (
                match_tier(item),
                0 if item["context"] == "Global" else 1,
                0 if item["name"] in PRIORITY_SYMBOLS else 1,
                len(item["name"]),
                item["name"],
            )
        )
        ranked = candidates[:40]

    after_token = code[end_pos:].lstrip()
    bracket_suffix = "[" if not after_token.startswith("[") else ""

    def format_insertion(item: Dict[str, Any]) -> str:
        return item["name"] + (bracket_suffix if item["is_function"] else "")

    matches = [format_insertion(item) for item in ranked]
    jupyter_types = [
        {
            "text": format_insertion(item),
            "displayText": item["display_text"],
            "type": item["kind"],
            "signature": item["primary_signature"],
        }
        for item in ranked
    ]

    return {
        "matches": matches,
        "cursor_start": start_pos,
        "cursor_end": end_pos,
        "metadata": {
            "_jupyter_types_experimental": jupyter_types,
        },
        "status": "ok",
    }


def compute_inspection(
    code: str,
    cursor_pos: int,
    mathics3_engine: Any,
    detail_level: int = 0,
) -> Dict[str, Any]:
    """Build Jupyter `inspect_reply` (`Shift+Tab`) with signatures, summary, and doc link."""
    word, _, _ = extract_token_at_cursor(code, cursor_pos)
    _, sym_map = get_system_catalog()
    user_map = {item["name"]: item for item in collect_user_symbols(mathics3_engine)}

    target_name = word if (word in sym_map or word in user_map) else None
    if not target_name:
        stripped_code = code[:cursor_pos].rstrip()
        if stripped_code.endswith("["):
            word_before_bracket, _, _ = extract_token_at_cursor(
                stripped_code[:-1], len(stripped_code) - 1
            )
            if word_before_bracket in sym_map or word_before_bracket in user_map:
                target_name = word_before_bracket
    if not target_name:
        enclosing = find_enclosing_function_call(code, cursor_pos)
        if enclosing and (enclosing in sym_map or enclosing in user_map):
            target_name = enclosing

    if not target_name:
        return {"status": "ok", "found": False, "data": {}, "metadata": {}}

    info = user_map.get(target_name) or sym_map.get(target_name)
    if not info:
        return {"status": "ok", "found": False, "data": {}, "metadata": {}}

    sigs = info.get("signatures") or [target_name]
    summary = info.get("summary") or ""
    descriptions = info.get("descriptions") or []
    url = info.get("url") or ""
    context = info.get("context") or "System"

    plain_lines = [f"{target_name} ({context} context)"]
    if summary:
        plain_lines.append(f"Summary: {summary}")
    plain_lines.append("")
    plain_lines.append("Signatures:")
    for s in sigs:
        plain_lines.append(f"  {s}")
    if descriptions:
        plain_lines.append("")
        for d in descriptions:
            plain_lines.append(f"- {d}")
    if url:
        plain_lines.append("")
        plain_lines.append(f"Reference: {url}")

    sig_html = "<br/>".join(f"<code>{html.escape(s)}</code>" for s in sigs)
    desc_html = "".join(
        f"<li style='margin-top:3px;'>{html.escape(d)}</li>" for d in descriptions
    )
    url_html = (
        f"<div style='margin-top:6px;font-size:12px;'><a href='{html.escape(url)}' target='_blank' rel='noopener'>Documentation Reference ↗</a></div>"
        if url
        else ""
    )
    html_card = (
        "<div style='font-family:Consolas,Menlo,monospace;font-size:13px;line-height:1.45;'>"
        f"<div><strong>{html.escape(target_name)}</strong> "
        f"<span style='color:#6e7781;font-size:11px;'>({html.escape(context)}`)</span></div>"
        + (
            f"<div style='color:#57606a;margin:3px 0 6px 0;font-family:sans-serif;'>{html.escape(summary)}</div>"
            if summary
            else ""
        )
        + f"<div style='background:#f6f8fa;padding:6px 8px;border-radius:4px;border:1px solid #d0d7de;'>{sig_html}</div>"
        + (
            f"<ul style='margin:6px 0 0 18px;padding:0;font-family:sans-serif;font-size:12.5px;'>{desc_html}</ul>"
            if desc_html
            else ""
        )
        + url_html
        + "</div>"
    )

    return {
        "status": "ok",
        "found": True,
        "data": {
            "text/plain": "\n".join(plain_lines),
            "text/html": html_card,
        },
        "metadata": {},
    }


def check_code_completeness(code: str) -> Dict[str, str]:
    """Check whether multi-line Mathics3 input has balanced brackets, strings, and comments."""
    stripped = code.strip()
    if not stripped:
        return {"status": "complete"}

    in_string = False
    escape = False
    comment_depth = 0
    stack: List[str] = []
    pairs = {"[": "]", "{": "}", "(": ")"}
    closers = {")", "]", "}"}

    i = 0
    n = len(code)
    while i < n:
        ch = code[i]
        nxt = code[i + 1] if i + 1 < n else ""

        if in_string:
            if escape:
                escape = False
            elif ch == "\\":
                escape = True
            elif ch == '"':
                in_string = False
            i += 1
            continue

        if comment_depth > 0:
            if ch == "(" and nxt == "*":
                comment_depth += 1
                i += 2
                continue
            if ch == "*" and nxt == ")":
                comment_depth -= 1
                i += 2
                continue
            i += 1
            continue

        if ch == "(" and nxt == "*":
            comment_depth += 1
            i += 2
            continue

        if ch == '"':
            in_string = True
            i += 1
            continue

        if ch in pairs:
            stack.append(pairs[ch])
        elif ch in closers:
            if not stack or stack[-1] != ch:
                return {"status": "invalid"}
            stack.pop()
        i += 1

    if in_string or comment_depth > 0 or stack:
        return {"status": "incomplete", "indent": "    "}

    return {"status": "complete"}
