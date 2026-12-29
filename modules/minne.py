"""
Session memory for work that is slow to redo.

Streamlit runs the whole script again on every click. The data must only live
in the user's session, so st.cache_data (shared by all sessions) is not used.
"""
from typing import Any, Callable
import streamlit as st


def en_gang(namn: str, underlag: Any, bygg: Callable[[], Any]) -> Any:
    """
    Run bygg() once and return the saved result until underlag changes.

    Args:
        namn: What is saved. Only the latest result per name is kept
        underlag: What the result depends on, e.g. a file hash
        bygg: Function that does the slow work
    """
    nyckel = f"en_gang_{namn}"
    sparat = st.session_state.get(nyckel)
    if sparat is None or sparat[0] != underlag:
        sparat = (underlag, bygg())
        st.session_state[nyckel] = sparat
    return sparat[1]
