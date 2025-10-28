import time
from pathlib import Path
from typing import Dict, List

try:
    import pandas as pd  # type: ignore
except Exception:  # pragma: no cover
    class _FakePandas:
        @staticmethod
        def DataFrame(data):
            return data

    pd = _FakePandas()  # type: ignore

try:
    import streamlit as st  # type: ignore
except Exception:  # pragma: no cover
    from types import SimpleNamespace

    class _Session(dict):
        def get(self, key, default=None):
            return super().get(key, default)

    def _fake_tabs(labels):
        return [SimpleNamespace(__enter__=lambda self: self, __exit__=lambda *a: False) for _ in labels]

    def _ctx():
        return SimpleNamespace(__enter__=lambda self: self, __exit__=lambda *a: False)

    st = SimpleNamespace(  # type: ignore
        header=print,
        subheader=print,
        write=print,
        warning=print,
        success=print,
        error=print,
        info=print,
        dataframe=lambda *args, **kwargs: None,
        table=lambda *args, **kwargs: None,
        tabs=_fake_tabs,
        columns=lambda n: [
            SimpleNamespace(
                __enter__=lambda self: self,
                __exit__=lambda *a: False,
                selectbox=lambda *a, **k: "",
                radio=lambda *a, **k: "",
                multiselect=lambda *a, **k: [],
                number_input=lambda *a, **k: 0,
            )
            for _ in range(n)
        ],
        file_uploader=lambda *args, **kwargs: None,
        button=lambda *args, **kwargs: False,
        form=lambda *_a, **_k: SimpleNamespace(__enter__=lambda self: self, __exit__=lambda *a: False, form_submit_button=lambda label: False),
        selectbox=lambda *args, **kwargs: "",
        radio=lambda *args, **kwargs: "",
        markdown=print,
        session_state=_Session(),
        experimental_rerun=lambda: None,
        number_input=lambda *args, **kwargs: 10,
        text_input=lambda *args, **kwargs: "",
        text_area=lambda *args, **kwargs: "",
        checkbox=lambda *args, **kwargs: False,
        multiselect=lambda *args, **kwargs: [],
        expander=lambda *args, **kwargs: SimpleNamespace(__enter__=lambda self: self, __exit__=lambda *a: False),
        download_button=lambda *args, **kwargs: None,
    )

import database
from utils import auth

QUIZ_UPLOAD_KEY = "quiz_upload_message"
QUIZ_SESSION_KEY = "active_quiz_id"
QUIZ_START_TIME_KEY = "quiz_start_time"
QUIZ_TEMPLATE_PATH = Path(__file__).resolve().parents[1] / "quiz_sample.csv"


def ensure_logged_in() -> bool:
    if not auth.current_user():
        st.warning("Vui lòng đăng nhập để sử dụng tính năng bài kiểm tra")
        return False
    return True


def teacher_tabs() -> None:
    tab_questions, tab_quizzes, tab_import = st.tabs(["Ngân hàng câu hỏi", "Tạo đề", "Nhập CSV"])

    with tab_questions:
        column1, column2 = st.columns(2)
        with column1:
            chapter = st.selectbox("Chương", options=["Tất cả", 1, 2, 3, 4, 5, 6])
        with column2:
            question_type = st.selectbox("Loại", options=["Tất cả", "Bắt buộc", "ôn tập"])
        questions = database.list_questions(
            None if chapter == "Tất cả" else int(chapter),
            None if question_type == "Tất cả" else question_type,
        )
        df = pd.DataFrame(questions)
        if not questions or getattr(df, "empty", False):
            st.info("Chưa có câu hỏi phù hợp")
        else:
            if hasattr(df, "__getitem__"):
                st.dataframe(df[["id", "question_text", "chapter", "question_type"]])
            else:
                st.dataframe(questions)

    with tab_quizzes:
        st.subheader("Tạo bài kiểm tra mới")
        questions = database.list_questions()
        question_options = {f"#{q['id']} - Ch{q['chapter']} - {q['question_type']}": q["id"] for q in questions}
        if not question_options:
            st.info("Ngân hàng câu hỏi đang trống. Vui lòng nhập thêm câu hỏi trước khi tạo bài kiểm tra.")
        else:
            with st.form("create_quiz"):
                name = st.text_input("Tên bài kiểm tra", key="quiz_name_input")
                description = st.text_area("Mô tả", key="quiz_description_input")
                chapter_hint = st.selectbox("Chương gợi ý", options=[None, 1, 2, 3, 4, 5, 6], key="quiz_chapter_hint")
                quiz_type = st.selectbox("Loại", options=[None, "Bắt buộc", "ôn tập", "mixed"], key="quiz_type_select")
                difficulty = st.selectbox("Độ khó", options=[None, "dễ", "trung bình", "khó"], key="quiz_difficulty_select")
                time_limit = st.number_input("Thời gian (giây)", min_value=0, step=60, key="quiz_time_limit")
                selected_questions = st.multiselect(
                    "Chọn câu hỏi",
                    list(question_options.keys()),
                    key="quiz_question_select",
                    help="Giữ Ctrl hoặc Shift để chọn nhiều câu, bao gồm cả câu ôn tập",
                )
                publish = st.checkbox("Xuất bản ngay", value=True, key="quiz_publish_checkbox")
                if st.form_submit_button("Tạo"):
                    if not name.strip():
                        st.error("Vui lòng nhập tên bài kiểm tra")
                    elif not selected_questions:
                        st.error("Vui lòng chọn ít nhất một câu hỏi")
                    else:
                        quiz_id = database.create_quiz(
                            {
                                "name": name.strip(),
                                "description": description.strip(),
                                "chapter_hint": chapter_hint if chapter_hint else None,
                                "quiz_type": quiz_type,
                                "difficulty_hint": difficulty,
                                "time_limit_seconds": int(time_limit) or None,
                                "created_by_user_id": auth.current_user()["id"],
                                "is_published": 1 if publish else 0,
                            },
                            [question_options[label] for label in selected_questions],
                        )
                        st.success(f"Đã tạo bài kiểm tra #{quiz_id}")
                        if hasattr(st, "rerun"):
                            st.rerun()
                        elif hasattr(st, "experimental_rerun"):
                            st.experimental_rerun()

        st.subheader("Danh sách bài kiểm tra")
        quizzes = database.list_quizzes()
        df_quiz = pd.DataFrame(quizzes)
        if not quizzes or getattr(df_quiz, "empty", False):
            st.info("Chưa có bài kiểm tra")
        else:
            if hasattr(df_quiz, "__getitem__"):
                st.dataframe(df_quiz[["id", "name", "quiz_type", "is_published", "created_at"]])
            else:
                st.dataframe(quizzes)

    with tab_import:
        st.subheader("Nhập câu hỏi từ CSV")
        st.caption("Tệp CSV này dùng để bổ sung hoặc cập nhật ngân hàng câu hỏi.")
        if QUIZ_TEMPLATE_PATH.exists():
            st.download_button(
                "Tải tệp mẫu quiz_sample.csv",
                data=QUIZ_TEMPLATE_PATH.read_bytes(),
                file_name="quiz_sample.csv",
                mime="text/csv",
            )
        uploaded = st.file_uploader("Chọn tệp CSV ngân hàng câu hỏi", type="csv")
        if uploaded is not None:
            temp_path = Path("/tmp/quiz_upload.csv")
            temp_path.write_bytes(uploaded.getbuffer())
            try:
                count = database.import_questions_from_csv(temp_path)
                st.success(f"Đã nhập {count} câu hỏi")
            except Exception as exc:  # pragma: no cover - streamlit feedback
                st.error(f"Lỗi nhập dữ liệu: {exc}")
            finally:
                temp_path.unlink(missing_ok=True)
        else:
            st.info("Vui lòng sử dụng đúng định dạng cột giống tệp mẫu `quiz_sample.csv` (Câu hỏi, đáp án, chương, loại câu hỏi...).")


def student_section() -> None:
    quizzes = database.list_quizzes(published_only=True)
    if not quizzes:
        st.info("Hiện chưa có bài kiểm tra nào được công bố")
        return

    quiz_map = {f"#{q['id']} - {q['name']}": q for q in quizzes}
    selected_label = st.selectbox("Chọn bài kiểm tra", list(quiz_map.keys()))
    selected_quiz = quiz_map[selected_label]
    st.markdown(f"**Mô tả:** {selected_quiz.get('description') or 'Không có'}")
    st.markdown(f"**Loại:** {selected_quiz.get('quiz_type') or 'N/A'} | **Chương gợi ý:** {selected_quiz.get('chapter_hint') or 'N/A'}")

    if st.button("Bắt đầu làm bài", key="start_quiz"):
        st.session_state[QUIZ_SESSION_KEY] = selected_quiz["id"]
        st.session_state[QUIZ_START_TIME_KEY] = time.time()
        if hasattr(st, "rerun"):
            st.rerun()
        elif hasattr(st, "experimental_rerun"):
            st.experimental_rerun()

    active_quiz_id = st.session_state.get(QUIZ_SESSION_KEY)
    if active_quiz_id:
        questions = database.get_quiz_questions(active_quiz_id)
        if not questions:
            st.warning("Bài kiểm tra này chưa có câu hỏi")
            return
        st.subheader(f"Làm bài: {database.get_quiz(active_quiz_id)['name']}")
        with st.form("quiz_attempt"):
            answers: Dict[int, str] = {}
            for row in questions:
                st.markdown(f"**Câu {row['order_no']}. {row['question_text']}**")
                chosen = st.radio(
                    "Chọn đáp án",
                    options=["A", "B", "C", "D"],
                    key=f"quiz_q_{row['id']}",
                    format_func=lambda opt: f"{opt} - {row[f'option_{opt.lower()}']}" if row.get(f"option_{opt.lower()}") else opt,
                )
                answers[row["id"]] = chosen
            submitted = st.form_submit_button("Nộp bài")
            if submitted:
                duration = int(time.time() - st.session_state.get(QUIZ_START_TIME_KEY, time.time()))
                attempt_id = database.record_quiz_attempt(
                    student_id=auth.current_user()["id"],
                    quiz_id=active_quiz_id,
                    answers=answers,
                    duration_seconds=max(duration, 1),
                )
                st.success(f"Đã ghi nhận kết quả (attempt #{attempt_id})")
                st.session_state.pop(QUIZ_SESSION_KEY, None)
                st.session_state.pop(QUIZ_START_TIME_KEY, None)
                if hasattr(st, "rerun"):
                    st.rerun()
                elif hasattr(st, "experimental_rerun"):
                    st.experimental_rerun()

    st.subheader("Lịch sử làm bài của bạn")
    attempts = database.student_attempts(auth.current_user()["id"])
    if attempts:
        df_attempts = pd.DataFrame(attempts)
        if hasattr(df_attempts, "__getitem__"):
            st.dataframe(df_attempts[["name", "score", "correct_count", "total_questions", "submitted_at"]])
        else:
            st.dataframe(attempts)
    else:
        st.info("Bạn chưa có lần làm bài nào")


def main() -> None:
    database.ensure_database()
    st.header("Hệ thống bài kiểm tra")
    if not ensure_logged_in():
        return
    role = auth.current_role()
    if role in ("admin", "teacher"):
        teacher_tabs()
    else:
        student_section()


if __name__ == "__main__":
    main()
