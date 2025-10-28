try:
    import pandas as pd  # type: ignore
except Exception:  # pragma: no cover
    class _FakePandas:
        @staticmethod
        def DataFrame(data):
            return data

    pd = _FakePandas()  # type: ignore

try:
    import matplotlib.pyplot as plt  # type: ignore
except Exception:  # pragma: no cover
    class _FakeAxes:
        def plot(self, *_args, **_kwargs):
            return None

        def bar(self, *_args, **_kwargs):
            return None

        def set_title(self, *_args, **_kwargs):
            return None

        def set_xlabel(self, *_args, **_kwargs):
            return None

        def set_ylabel(self, *_args, **_kwargs):
            return None

        def legend(self, *_args, **_kwargs):
            return None

    class _FakeFigure:
        def tight_layout(self):
            return None

    class _FakeMatplotlib:
        def subplots(self, *_args, **_kwargs):
            return _FakeFigure(), _FakeAxes()

    plt = _FakeMatplotlib()  # type: ignore

try:
    import streamlit as st  # type: ignore
except Exception:  # pragma: no cover
    from types import SimpleNamespace

    st = SimpleNamespace(  # type: ignore
        header=print,
        subheader=print,
        write=print,
        metric=lambda *args, **kwargs: None,
        columns=lambda n: [SimpleNamespace(__enter__=lambda self: self, __exit__=lambda *a: False, metric=lambda *a, **k: None) for _ in range(n)],
        pyplot=lambda *args, **kwargs: None,
        dataframe=lambda *args, **kwargs: None,
        info=print,
        warning=print,
    )

from datetime import datetime, timedelta

import database
from utils import auth, helpers


def ensure_logged_in() -> bool:
    if not auth.current_user():
        st.warning("Vui lòng đăng nhập để xem dashboard")
        return False
    return True


def render_teacher_dashboard() -> None:
    col1, col2 = st.columns(2)
    attendance = database.attendance_summary()
    if attendance:
        fig, ax = plt.subplots(figsize=(5, 3))
        dates = [row["date"] for row in attendance]
        present = [row["present"] for row in attendance]
        absent = [row["absent"] for row in attendance]
        excused = [row["excused"] for row in attendance]
        ax.plot(dates, present, label="Có mặt")
        ax.plot(dates, absent, label="Vắng")
        ax.plot(dates, excused, label="Có phép")
        ax.set_title("Chuyên cần theo ngày")
        ax.set_xlabel("Ngày")
        ax.set_ylabel("Số lượt")
        ax.legend()
        with col1:
            st.subheader("Chuyên cần")
            st.pyplot(fig)
    else:
        with col1:
            st.info("Chưa có dữ liệu chuyên cần")

    quiz_stats = database.quiz_performance_summary()
    if quiz_stats:
        fig, ax = plt.subplots(figsize=(5, 3))
        labels = [f"Ch{row['chapter']} {row['question_type']}" for row in quiz_stats]
        values = [row["accuracy"] * 100 for row in quiz_stats]
        ax.bar(labels, values)
        ax.set_title("Độ chính xác theo chương")
        ax.set_ylabel("% đúng")
        with col2:
            st.subheader("Bài kiểm tra")
            st.pyplot(fig)
    else:
        with col2:
            st.info("Chưa có dữ liệu bài kiểm tra")

    class_stats = database.class_comparison_summary()
    if class_stats:
        fig, ax = plt.subplots(figsize=(6, 3))
        labels = [row["class_name"] for row in class_stats]
        avg_ck1 = [row["avg_ck1"] for row in class_stats]
        avg_ck2 = [row["avg_ck2"] for row in class_stats]
        x = range(len(labels))
        ax.bar([i - 0.2 for i in x], avg_ck1, width=0.4, label="HK1")
        ax.bar([i + 0.2 for i in x], avg_ck2, width=0.4, label="HK2")
        ax.set_xticks(list(x))
        ax.set_xticklabels(labels)
        ax.set_title("So sánh điểm cuối kỳ")
        ax.legend()
        st.subheader("So sánh lớp")
        st.pyplot(fig)
    else:
        st.info("Chưa có dữ liệu điểm lớp")

    top_students = database.leaderboard()
    if top_students:
        st.subheader("Top học sinh")
        df_top = pd.DataFrame(top_students)
        if hasattr(df_top, "__getitem__"):
            st.dataframe(df_top[["full_name", "class_name", "avg_score"]])
        else:
            st.dataframe(top_students)
    else:
        st.info("Chưa có dữ liệu leaderboard")


def render_student_dashboard() -> None:
    user = auth.current_user() or {}
    student_id = user.get("id")
    if not student_id:
        st.warning("Không tìm thấy thông tin học sinh")
        return

    st.subheader("Tổng quan cá nhân")
    score_rows = [row for row in database.list_scores() if row.get("student_id") == student_id]
    years = sorted({row["school_year"] for row in score_rows}, reverse=True)
    if years:
        selected_year = st.selectbox("Chọn năm học", years)
        record = next((row for row in score_rows if row["school_year"] == selected_year), None)
        if record:
            final_score = helpers.compute_final_score(record)
            cols = st.columns(2)
            with cols[0]:
                st.metric("Điểm trung bình", final_score if final_score is not None else "Đang cập nhật")
            with cols[1]:
                st.metric("Lớp", user.get("class_name", ""))
            score_table = [{"Hạng mục": field.upper(), "Điểm": record.get(field)} for field in database.SCORE_FIELDS]
            if hasattr(pd, "DataFrame"):
                st.dataframe(pd.DataFrame(score_table))
            else:
                for item in score_table:
                    st.write(f"{item['Hạng mục']}: {item['Điểm']}")
        else:
            st.info("Chưa có dữ liệu điểm cho năm học đã chọn")
    else:
        st.info("Chưa có dữ liệu điểm")

    st.subheader("Lịch sử bài kiểm tra")
    attempts = database.student_attempts(student_id)
    if attempts:
        avg_score = round(sum(attempt.get("score", 0) for attempt in attempts) / len(attempts), 2)
        st.metric("Điểm trung bình các lần làm", avg_score)
        formatted_attempts = []
        for attempt in attempts[:10]:
            item = dict(attempt)
            submitted = item.get("submitted_at")
            if isinstance(submitted, datetime):
                item["submitted_at"] = submitted.strftime("%d/%m/%Y %H:%M")
            formatted_attempts.append(item)
        if hasattr(pd, "DataFrame"):
            df_attempts = pd.DataFrame(formatted_attempts)
            columns_order = [col for col in ["name", "score", "correct_count", "total_questions", "submitted_at", "passed"] if col in df_attempts.columns]
            st.dataframe(df_attempts[columns_order])
        else:
            for item in formatted_attempts:
                st.write(f"{item.get('name', 'Bài kiểm tra')}: {item.get('score', 0)} điểm")
    else:
        st.info("Chưa có bài kiểm tra nào")

    st.subheader("Chuyên cần 30 ngày gần nhất")
    end_date = datetime.utcnow().date()
    start_date = end_date - timedelta(days=30)
    attendance_rows = database.list_attendance(start_date.isoformat(), end_date.isoformat(), user.get("class_name"))
    personal_attendance = [row for row in attendance_rows if row.get("student_id") == student_id]
    if personal_attendance:
        present = sum(1 for row in personal_attendance if row.get("status") == "present")
        absent = sum(1 for row in personal_attendance if row.get("status") == "absent")
        excused = sum(1 for row in personal_attendance if row.get("status") == "excused")
        cols = st.columns(3)
        cols[0].metric("Có mặt", present)
        cols[1].metric("Vắng", absent)
        cols[2].metric("Có phép", excused)
        if hasattr(pd, "DataFrame"):
            df_attendance = pd.DataFrame(personal_attendance)
            columns_order = [col for col in ["date", "status", "note"] if col in df_attendance.columns]
            df_attendance = df_attendance.sort_values("date", ascending=False)
            st.dataframe(df_attendance[columns_order])
        else:
            for row in personal_attendance:
                st.write(f"{row.get('date')}: {row.get('status')}")
    else:
        st.info("Chưa có dữ liệu chuyên cần trong 30 ngày")


def main() -> None:
    database.ensure_database()
    st.header("Dashboard")
    if not ensure_logged_in():
        return
    role = auth.current_role()
    if role == "student":
        render_student_dashboard()
    else:
        render_teacher_dashboard()


if __name__ == "__main__":
    main()
