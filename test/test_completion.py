# -*- coding: utf-8 -*-
"""
Unit tests for Mathics3 Jupyter Kernel autocompletion (`do_complete`),
signature/doc inspection (`do_inspect`), and multi-line completeness (`do_is_complete`).
"""

from mathics.session import MathicsSession

from mathics3_jupyter_kernel.completion import (
    check_code_completeness,
    compute_completions,
    compute_inspection,
)


def test_builtin_completions_ranking():
    session = MathicsSession()
    reply = compute_completions("Plot[Sin[x], {x, 0, Pi}] + Int", 30, session)
    assert reply["status"] == "ok"
    assert reply["cursor_start"] == 27
    assert reply["cursor_end"] == 30
    assert "Integrate[" in reply["matches"]
    assert reply["matches"][0] == "Integrate["
    assert "Integers" in reply["matches"]

    # If `[` is already present after the token, do not append a second `[`
    reply_existing_bracket = compute_completions("Int[x]", 3, session)
    assert reply_existing_bracket["matches"][0] == "Integrate"

    types_meta = reply["metadata"]["_jupyter_types_experimental"]
    int_meta = next(item for item in types_meta if item["text"] == "Integrate[")
    assert int_meta["type"] == "function"
    assert "Integrate[" in int_meta["signature"]
    assert "—" in int_meta["displayText"]


def test_user_symbol_completion_and_inspection():
    session = MathicsSession()
    session.evaluate("myCustomRotor[x_] := x^2 + 1")

    comp = compute_completions("myCust", 6, session)
    assert "myCustomRotor[" in comp["matches"]

    insp = compute_inspection("myCustomRotor[5]", 15, session)
    assert insp["status"] == "ok"
    assert insp["found"] is True
    assert "myCustomRotor" in insp["data"]["text/plain"]
    assert "Global" in insp["data"]["text/plain"]


def test_enclosing_function_inspection():
    session = MathicsSession()
    # Cursor is right after opening bracket Integrate[| (as resolved by JupyterLab documentation panel)
    insp_open = compute_inspection("Integrate[", len("Integrate["), session)
    assert insp_open["status"] == "ok"
    assert insp_open["found"] is True
    assert "Integrate[" in insp_open["data"]["text/plain"]

    # Cursor is inside Integrate[Sin[x], |
    code = "Integrate[Sin[x], "
    insp = compute_inspection(code, len(code), session)
    assert insp["status"] == "ok"
    assert insp["found"] is True
    assert "Integrate[" in insp["data"]["text/plain"]
    assert "Integrate[" in insp["data"]["text/html"]


def test_magic_and_python_cell_completions():
    session = MathicsSession()
    magic_comp = compute_completions("%py", 3, session)
    assert "%python" in magic_comp["matches"]
    assert "%py" in magic_comp["matches"]

    py_ns = {"custom_tensor_var": 42}
    py_comp = compute_completions("%python\ncustom_ten", 18, session, py_ns)
    assert "custom_tensor_var" in py_comp["matches"]


def test_code_completeness():
    assert (
        check_code_completeness("Integrate[Sin[x], {x, 0, Pi}]")["status"] == "complete"
    )
    assert (
        check_code_completeness("Integrate[Sin[x], {x, 0, Pi}")["status"]
        == "incomplete"
    )
    assert (
        check_code_completeness("Plot[Sin[x], {x, 0, Pi}] (* unclosed comment")[
            "status"
        ]
        == "incomplete"
    )
    assert check_code_completeness("Sin[x}]")["status"] == "invalid"
