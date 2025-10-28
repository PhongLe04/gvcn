import datetime

try:
    import pandas as pd  # type: ignore
except Exception:  # pragma: no cover
    class _FakeFrame:
        def __init__(self, data):
            self._data = data

    class _FakePandas:
        def DataFrame(self, data):
            return _FakeFrame(data)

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

    st = SimpleNamespace(  # type: ignore
        header=print,
        subheader=print,
        write=print,
        warning=print,
        success=print,
        error=print,
        info=print,
        form=lambda *_args, **_kwargs: SimpleNamespace(__enter__=lambda self: self, __exit__=lambda *a: False, form_submit_button=lambda label: False, text_input=lambda *a, **k: "", date_input=lambda *a, **k: datetime.date.today(), selectbox=lambda *a, **k: "", checkbox=lambda *a, **k: True),
        columns=lambda n: [SimpleNamespace(selectbox=lambda *a, **k: "", text_input=lambda *a, **k: "", date_input=lambda *a, **k: datetime.date.today(), text_area=lambda *a, **k: "", form_submit_button=lambda l: False)] * n,
        dataframe=lambda *args, **kwargs: None,
        button=lambda *args, **kwargs: False,
        tabs=_fake_tabs,
        selectbox=lambda *args, **kwargs: "",
        experimental_rerun=lambda: None,
        session_state=_Session(),
    )

import database
from utils import auth


def ensure_teacher() -> bool:
    if not auth.current_user():
        st.warning("Vui lòng đăng nhập với tài khoản giáo viên")
        return False
    if not auth.require_role("admin", "teacher"):
        st.warning("Bạn không có quyền truy cập trang này")
        return False
    return True


def render_student_table() -> None:
    all_students = database.list_students()
    class_options = sorted({row["class_name"] for row in all_students})
    selected_class = st.selectbox("Lọc theo lớp", ["Tất cả"] + class_options, key="student_class_filter")
    filtered_students = database.list_students(None if selected_class == "Tất cả" else selected_class)
    df = pd.DataFrame(filtered_students)
    if getattr(df, "empty", False):
        st.info("Chưa có dữ liệu học sinh")
        return
    st.dataframe(df)


def add_student_form():
    with st.form("add_student"):
        student_code = st.text_input("Mã học sinh")
        full_name = st.text_input("Họ tên")
        class_name = st.text_input("Lớp")
        dob = st.date_input("Ngày sinh")
        email = st.text_input("Email")
        phone = st.text_input("Điện thoại")
        if st.form_submit_button("Thêm học sinh"):
            if not student_code or not full_name or not class_name:
                st.error("Vui lòng nhập đủ thông tin bắt buộc")
            else:
                database.add_student(
                    {
                        "student_code": student_code.strip(),
                        "full_name": full_name.strip(),
                        "class_name": class_name.strip(),
                        "dob": dob.isoformat(),
                        "email": email.strip() or None,
                        "phone": phone.strip() or None,
                    }
                )
                st.success("Đã thêm học sinh")
                if hasattr(st, "rerun"):
                    st.rerun()
                elif hasattr(st, "experimental_rerun"):
                    st.experimental_rerun()


def edit_student_form():
    students = database.list_students()
    options = {f"{item['student_code']} - {item['full_name']}": item for item in students}
    if not options:
        return
    selected_label = st.selectbox("Chọn học sinh để chỉnh sửa", ["Chọn"] + list(options.keys()))
    if selected_label == "Chọn":
        return
    student = options[selected_label]
    raw_dob = student.get("dob")
    if isinstance(raw_dob, datetime.date):
        dob_value = raw_dob
    elif isinstance(raw_dob, str) and raw_dob:
        try:
            dob_value = datetime.date.fromisoformat(raw_dob)
        except ValueError:
            dob_value = datetime.date.today()
    else:
        dob_value = datetime.date.today()
    with st.form("edit_student"):
        full_name = st.text_input("Họ tên", value=student["full_name"]).strip()
        class_name = st.text_input("Lớp", value=student["class_name"]).strip()
        dob = st.date_input("Ngày sinh", value=dob_value)
        email = st.text_input("Email", value=student.get("email", ""))
        phone = st.text_input("Điện thoại", value=student.get("phone", ""))
        is_active = st.checkbox("Đang theo học", value=bool(student.get("is_active", 1)))
        if st.form_submit_button("Cập nhật"):
            database.update_student(
                student["id"],
                {
                    "full_name": full_name,
                    "class_name": class_name,
                    "dob": dob.isoformat(),
                    "email": email.strip() or None,
                    "phone": phone.strip() or None,
                    "is_active": 1 if is_active else 0,
                },
            )
            st.success("Đã cập nhật")
            if hasattr(st, "rerun"):
                st.rerun()
            elif hasattr(st, "experimental_rerun"):
                st.experimental_rerun()


def delete_student_form():
    students = database.list_students()
    options = {f"{item['student_code']} - {item['full_name']}": item for item in students}
    if not options:
        return
    selected_label = st.selectbox("Chọn học sinh để xóa", ["Chọn"] + list(options.keys()), key="delete_student")
    if selected_label == "Chọn":
        return
    student = options[selected_label]
    if st.button("Xác nhận xóa", type="primary"):
        database.delete_student(student["id"])
        st.success("Đã xóa học sinh")
        if hasattr(st, "rerun"):
            st.rerun()
        elif hasattr(st, "experimental_rerun"):
            st.experimental_rerun()


def main():
    database.ensure_database()
    st.header("Quản lý học sinh")
    if not ensure_teacher():
        return

    tab1, tab2, tab3 = st.tabs(["Danh sách", "Thêm học sinh", "Tùy chọn khác"])

    with tab1:
        render_student_table()

    with tab2:
        add_student_form()

    with tab3:
        st.subheader("Chỉnh sửa")
        edit_student_form()
        st.subheader("Xóa")
        delete_student_form()


if __name__ == "__main__":
    main()
