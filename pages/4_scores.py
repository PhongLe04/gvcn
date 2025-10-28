import csv
import io
from pathlib import Path
from typing import Any, Dict, List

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
        def bar(self, *_args, **_kwargs):
            return None

        def set_title(self, *_args, **_kwargs):
            return None

        def set_ylabel(self, *_args, **_kwargs):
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

    class _Session(dict):
        def get(self, key, default=None):
            return super().get(key, default)

    st = SimpleNamespace(  # type: ignore
        header=print,
        subheader=print,
        success=print,
        info=print,
        warning=print,
        error=print,
        dataframe=lambda *args, **kwargs: None,
        form=lambda *_a, **_k: SimpleNamespace(__enter__=lambda self: self, __exit__=lambda *a: False, form_submit_button=lambda label: False),
        selectbox=lambda *args, **kwargs: "",
        number_input=lambda *args, **kwargs: 0.0,
        pyplot=lambda *args, **kwargs: None,
        file_uploader=lambda *args, **kwargs: None,
        download_button=lambda *args, **kwargs: None,
        session_state=_Session(),
    )

import database
from utils import auth, helpers
SCORE_FIELDS = list(database.SCORE_FIELDS)
SCHOOL_YEARS = ["2024-2025", "2025-2026"]
SCORE_TEMPLATE_PATH = Path(__file__).resolve().parents[1] / "scores_sample.csv"
CSV_STATE_KEY = "score_csv_state"


def _build_class_score_template(class_name: str, school_year: str, students: List[Dict[str, Any]]) -> bytes:
    class_students = [s for s in students if s.get("class_name") == class_name]
    score_rows = database.list_scores(class_filter=class_name, school_year=school_year)
    score_map = {row["student_id"]: row for row in score_rows}
    fieldnames = ["student_code", "full_name", "class_name", "school_year", *SCORE_FIELDS]
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=fieldnames)
    writer.writeheader()
    for student in class_students:
        row = {
            "student_code": student.get("student_code", ""),
            "full_name": student.get("full_name", ""),
            "class_name": student.get("class_name", ""),
            "school_year": school_year,
        }
        current_scores = score_map.get(student["id"], {})
        for field in SCORE_FIELDS:
            value = current_scores.get(field)
            row[field] = "" if value is None else value
        writer.writerow(row)
    return buffer.getvalue().encode("utf-8")


def ensure_logged_in() -> bool:
    if not auth.current_user():
        st.warning("Vui lòng đăng nhập để truy cập điểm số")
        return False
    return True


def teacher_view() -> None:
    st.subheader("Nhập điểm")
    students = database.list_students()
    if not students:
        st.info("Chưa có học sinh")
        return
    student_map = {f"{s['student_code']} - {s['full_name']}": s for s in students}
    with st.form("score_form"):
        student_label = st.selectbox("Chọn học sinh", list(student_map.keys()))
        school_year = st.selectbox("Năm học", SCHOOL_YEARS)
        selected_student = student_map[student_label]
        current_record = database.get_student_score(selected_student["id"], school_year) or {}
        inputs: Dict[str, float] = {}
        for field in SCORE_FIELDS:
            default_value = current_record.get(field)
            inputs[field] = st.number_input(
                field.upper(),
                min_value=0.0,
                max_value=10.0,
                step=0.1,
                value=float(default_value) if default_value is not None else 0.0,
            )
        submitted = st.form_submit_button("Lưu điểm")
        if submitted:
            database.upsert_score(selected_student["id"], school_year, inputs)
            st.success("Đã cập nhật điểm")

    st.subheader("Nhập điểm từ CSV")
    class_options = sorted({s["class_name"] for s in students})
    if not class_options:
        st.info("Chưa có lớp để nhập CSV")
    else:
        selected_class = st.selectbox("Chọn lớp", class_options, key="score_csv_class")
        selected_year = st.selectbox("Năm học cho CSV", SCHOOL_YEARS, key="score_csv_year")
        template_bytes = _build_class_score_template(selected_class, selected_year, students)
        st.download_button(
            label=f"Tải danh sách lớp {selected_class}",
            data=template_bytes,
            file_name=f"scores_{selected_class}_{selected_year}.csv",
            mime="text/csv",
            key="download_class_scores",
        )
        if SCORE_TEMPLATE_PATH.exists():
            st.download_button(
                label="Tải file mẫu trống",
                data=SCORE_TEMPLATE_PATH.read_bytes(),
                file_name="scores_sample.csv",
                mime="text/csv",
                key="download_blank_scores",
            )

        uploaded = st.file_uploader("Chọn tệp CSV điểm", type="csv", key="scores_csv_upload")
        if uploaded is not None:
            content = uploaded.getvalue()
            try:
                prepared = database.prepare_scores_from_bytes(content, school_year=selected_year, class_name=selected_class)
            except Exception as exc:  # pragma: no cover - streamlit feedback
                st.error(f"Không thể đọc tệp: {exc}")
            else:
                st.session_state[CSV_STATE_KEY] = {
                    "class": selected_class,
                    "year": selected_year,
                    "content": content,
                    "prepared": prepared,
                }
                st.success(f"Đã tải {len(prepared['preview'])} dòng hợp lệ để xem trước")

        csv_state = st.session_state.get(CSV_STATE_KEY)
        if csv_state and csv_state.get("class") == selected_class and csv_state.get("year") == selected_year:
            prepared = csv_state["prepared"]
            if prepared["preview"]:
                st.markdown("#### Xem trước dữ liệu sẽ cập nhật")
                preview_df = pd.DataFrame(prepared["preview"])
                st.dataframe(preview_df)
            else:
                st.info("Không có bản ghi hợp lệ nào để cập nhật.")
            if prepared["missing"]:
                st.warning("Không tìm thấy mã học sinh: " + ", ".join(prepared["missing"]))
            if prepared["skipped"]:
                st.info("Bỏ qua do không khớp lớp hoặc thiếu năm học: " + ", ".join(prepared["skipped"]))
            if prepared["errors"]:
                st.error("Giá trị không hợp lệ:\n" + "\n".join(prepared["errors"]))
            if prepared["preview"] and not prepared["errors"]:
                if st.button("Cập nhật điểm từ CSV", key="confirm_scores_csv"):
                    result = database.apply_score_import(prepared)
                    st.success(f"Đã cập nhật điểm cho {result['updated']} học sinh")
                    if result["missing"]:
                        st.warning("Không tìm thấy mã học sinh: " + ", ".join(result["missing"]))
                    if result["skipped"]:
                        st.info("Bỏ qua do không khớp lớp hoặc thiếu năm học: " + ", ".join(result["skipped"]))
                    st.session_state.pop(CSV_STATE_KEY, None)
                    if hasattr(st, "rerun"):
                        st.rerun()

    st.subheader("Bảng điểm")
    class_filter = st.selectbox("Lọc lớp", ["Tất cả"] + sorted({s["class_name"] for s in students}))
    year_filter = st.selectbox("Năm học", ["Tất cả"] + SCHOOL_YEARS, key="year_view")
    rows = database.list_scores(None if class_filter == "Tất cả" else class_filter, None if year_filter == "Tất cả" else year_filter)
    df = pd.DataFrame(rows)
    if not rows or getattr(df, "empty", False):
        st.info("Chưa có dữ liệu điểm")
    else:
        if hasattr(df, "apply"):
            df["final"] = df.apply(helpers.compute_final_score, axis=1)
            st.dataframe(df[["full_name", "class_name", "school_year", "final"] + SCORE_FIELDS])
        else:
            for row in rows:
                row["final"] = helpers.compute_final_score(row)
            st.dataframe(rows)



def student_view() -> None:
    st.subheader("Bảng điểm cá nhân")
    student_id = auth.current_user()["id"]
    year = st.selectbox("Chọn năm học", SCHOOL_YEARS)
    record = database.get_student_score(student_id, year)
    if not record:
        st.info("Chưa có dữ liệu điểm")
        return
    final_score = helpers.compute_final_score(record)
    st.write(f"Điểm trung bình: **{final_score if final_score is not None else 'Đang cập nhật'}**")
    for field in SCORE_FIELDS:
        st.write(f"{field.upper()}: {record.get(field) if record.get(field) is not None else 'N/A'}")


def main() -> None:
    database.ensure_database()
    st.header("Quản lý điểm")
    if not ensure_logged_in():
        return
    role = auth.current_role()
    if role in ("admin", "teacher"):
        teacher_view()
    else:
        student_view()


if __name__ == "__main__":
    main()
