try:
    import pandas as pd  # type: ignore
except Exception:  # pragma: no cover
    class _FakeTimestamp:
        def __init__(self, val):
            self._val = val

        def strftime(self, _fmt):
            return str(self._val)

        @staticmethod
        def today():
            return _FakeTimestamp("2024-01-01")

    class _FakePandas:
        @staticmethod
        def DataFrame(data):
            return data

        Timestamp = _FakeTimestamp

    pd = _FakePandas()  # type: ignore

try:
    import streamlit as st  # type: ignore
except Exception:  # pragma: no cover
    from types import SimpleNamespace

    class _Session(dict):
        def get(self, key, default=None):
            return super().get(key, default)

    st = SimpleNamespace(  # type: ignore
        set_page_config=lambda **_kwargs: None,
        title=print,
        markdown=lambda *args, **kwargs: print(*args),
        selectbox=lambda *args, **kwargs: "teacher",
        text_input=lambda *args, **kwargs: "",
        button=lambda *args, **kwargs: False,
        experimental_rerun=lambda: None,
        write=lambda *args, **kwargs: None,
        columns=lambda n: [SimpleNamespace(metric=lambda *a, **k: None) for _ in range(n)],
        metric=lambda *args, **kwargs: None,
        dataframe=lambda *args, **kwargs: None,
        table=lambda *args, **kwargs: None,
        info=lambda *args, **kwargs: None,
        error=lambda *args, **kwargs: None,
        success=lambda *args, **kwargs: None,
        image=lambda *args, **kwargs: None,
        sidebar=SimpleNamespace(info=lambda *a, **k: None, markdown=lambda *a, **k: None, image=lambda *a, **k: None, success=lambda *a, **k: None, button=lambda *a, **k: False),
        session_state=_Session(),
        title_body=None,
        columns_body=None,
        subheader=lambda *args, **kwargs: None,
    )

import database
from utils import auth

st.set_page_config(page_title="EduTrack 10", page_icon="🎓", layout="wide")

def render_login() -> None:
    st.title("EduTrack 10")
    st.markdown("### Đăng nhập hệ thống")

    role = st.selectbox("Chọn vai trò", ["teacher", "student"], format_func=lambda r: "Giáo viên/Quản trị" if r == "teacher" else "Học sinh")
    username = st.text_input("Tên đăng nhập")
    password = st.text_input("Mật khẩu", type="password")
    if st.button("Đăng nhập", type="primary"):
        if auth.login(username.strip(), password.strip(), role):
            if hasattr(st, "rerun"):
                st.rerun()
            elif hasattr(st, "experimental_rerun"):
                st.experimental_rerun()
        else:
            st.error("Sai tên đăng nhập hoặc mật khẩu")


def render_home() -> None:
    st.title("📊 Tổng quan EduTrack 10")
    role = auth.current_role()
    user = auth.current_user() or {}
    st.write(f"Xin chào **{user.get('full_name', user.get('username'))}**!")

    col1, col2, col3 = st.columns(3)
    students = database.list_students()
    with col1:
        st.metric("Học sinh", len(students))

    quizzes = database.fetch_all("SELECT COUNT(*) AS total FROM quizzes;")
    with col2:
        st.metric("Bài kiểm tra", quizzes[0]["total"] if quizzes else 0)

    attempts = database.fetch_all("SELECT COUNT(*) AS total FROM quiz_attempts;")
    with col3:
        st.metric("Lượt làm bài", attempts[0]["total"] if attempts else 0)

    if role != "student":
        latest_att = database.list_attendance("2024-01-01", pd.Timestamp.today().strftime("%Y-%m-%d"))
        df = pd.DataFrame(latest_att)
        if latest_att and getattr(df, "empty", False) is False:
            st.subheader("Chuyên cần gần đây")
            if hasattr(df, "__getitem__") and hasattr(df, "head"):
                st.dataframe(df[["date", "full_name", "class_name", "status"]].head(10))
            else:
                st.dataframe(latest_att[:10])
    else:
        st.subheader("Kết quả làm bài gần đây")
        attempts = database.student_attempts(user.get("id"))[:5]
        if attempts:
            df_attempts = pd.DataFrame(attempts)
            if hasattr(df_attempts, "__getitem__"):
                st.table(df_attempts[["name", "score", "correct_count", "total_questions"]])
            else:
                st.table(attempts)
        else:
            st.info("Bạn chưa có lần làm bài nào.")


def main() -> None:
    database.ensure_database()

    with st.sidebar:
        st.image("https://static.streamlit.io/examples/dog.jpg", width=120)
        if auth.current_user():
            st.success(f"Đăng nhập: {auth.current_user().get('username')}")
            if st.button("Đăng xuất"):
                auth.logout()
                if hasattr(st, "rerun"):
                    st.rerun()
                elif hasattr(st, "experimental_rerun"):
                    st.experimental_rerun()
        else:
            st.info("Vui lòng đăng nhập")
        st.markdown("---")
        st.markdown("EduTrack 10 - Quản lý môn Tin học 10")

    if not auth.current_user():
        render_login()
    else:
        render_home()


if __name__ == "__main__":
    main()
