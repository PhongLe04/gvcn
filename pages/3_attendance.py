import datetime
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

    st = SimpleNamespace(  # type: ignore
        header=print,
        subheader=print,
        info=print,
        warning=print,
        success=print,
        error=print,
        dataframe=lambda *args, **kwargs: None,
        tabs=_fake_tabs,
        form=lambda *_a, **_k: SimpleNamespace(__enter__=lambda self: self, __exit__=lambda *a: False, form_submit_button=lambda label: False),
        selectbox=lambda *args, **kwargs: "",
        date_input=lambda *args, **kwargs: datetime.date.today(),
        radio=lambda *args, **kwargs: "present",
        text_input=lambda *args, **kwargs: "",
        text_area=lambda *args, **kwargs: "",
        button=lambda *args, **kwargs: False,
        columns=lambda n: [
            SimpleNamespace(
                __enter__=lambda self: self,
                __exit__=lambda *a: False,
                date_input=lambda *a, **k: datetime.date.today(),
            )
            for _ in range(n)
        ],
        expander=lambda *args, **kwargs: SimpleNamespace(__enter__=lambda self: self, __exit__=lambda *a: False),
        session_state=_Session(),
        experimental_rerun=lambda: None,
    )

import database
from utils import auth


STATUS_KEYS = ["present", "absent", "excused"]
STATUS_LABELS = {
    "present": "Có mặt",
    "absent": "Vắng",
    "excused": "Có phép",
}
STATUS_BADGES = {
    "present": "🟢 Có mặt",
    "absent": "🔴 Vắng",
    "excused": "🔵 Có phép",
}


def _date_range(start: datetime.date, end: datetime.date):
    current = start
    while current <= end:
        yield current
        current += datetime.timedelta(days=1)


def _coerce_date(value: object) -> datetime.date:
    if isinstance(value, datetime.datetime):
        return value.date()
    if isinstance(value, datetime.date):
        return value
    if isinstance(value, str):
        return datetime.date.fromisoformat(value)
    raise ValueError("Không thể chuyển đổi giá trị ngày")


def ensure_logged_in() -> bool:
    if not auth.current_user():
        st.warning("Vui lòng đăng nhập để truy cập chuyên cần")
        return False
    return True


def teacher_view() -> None:
    st.subheader("Đánh dấu chuyên cần")
    classes = sorted({row["class_name"] for row in database.list_students()})
    class_choice = st.selectbox("Chọn lớp", options=classes)
    date_value = st.date_input("Ngày", value=datetime.date.today())
    students = database.list_students(class_choice)
    if not students:
        st.info("Không có học sinh trong lớp")
        return
    existing = {
        rec["student_id"]: rec
        for rec in database.list_attendance(date_value.isoformat(), date_value.isoformat(), class_choice)
    }
    with st.form("attendance_form"):
        records: List[Dict[str, str]] = []
        for student in students:
            current = existing.get(student["id"], {})
            selected = current.get("status", "present")
            try:
                default_index = STATUS_KEYS.index(selected)
            except ValueError:
                default_index = 0
            status = st.radio(
                f"{student['student_code']} - {student['full_name']}",
                options=STATUS_KEYS,
                index=default_index,
                key=f"att_{student['id']}_{date_value}",
                format_func=lambda opt: STATUS_BADGES.get(opt, opt),
                horizontal=True,
            )
            note = st.text_input(
                "Ghi chú",
                key=f"note_{student['id']}_{date_value}",
                value=current.get("note", ""),
            )
            records.append(
                {
                    "student_id": student["id"],
                    "date": date_value.isoformat(),
                    "status": status,
                    "note": note,
                    "marked_by_user_id": auth.current_user()["id"],
                }
            )
        if st.form_submit_button("Lưu chuyên cần"):
            database.upsert_attendance(records)
            st.success("Đã lưu chuyên cần")
            if hasattr(st, "rerun"):
                st.rerun()
            elif hasattr(st, "experimental_rerun"):
                st.experimental_rerun()

    st.subheader("Thống kê chuyên cần")
    col1, col2 = st.columns(2)
    with col1:
        start_date = st.date_input("Từ ngày", datetime.date.today() - datetime.timedelta(days=14), key="att_start")
    with col2:
        end_date = st.date_input("Đến ngày", datetime.date.today(), key="att_end")
    records = database.list_attendance(start_date.isoformat(), end_date.isoformat(), class_choice)
    df = pd.DataFrame(records)
    if not records or getattr(df, "empty", False):
        st.info("Chưa có dữ liệu trong khoảng này")
    else:
        if hasattr(df, "__getitem__"):
            df = df.copy()
            df["status"] = df["status"].map(STATUS_LABELS).fillna(df["status"])
            st.dataframe(df[["date", "full_name", "status", "note"]])
        else:
            for rec in records:
                rec["status"] = STATUS_LABELS.get(rec.get("status"), rec.get("status"))
            st.dataframe(records)

    st.subheader("Đơn xin phép")
    requests = database.list_attendance_requests()
    if not requests:
        st.info("Chưa có đơn xin phép")
    else:
        for item in requests:
            with st.expander(f"Đơn #{item['id']} - {item['full_name']} ({item['status']})"):
                st.write(f"Từ {item['start_date']} đến {item['end_date']}")
                st.write(f"Lý do: {item.get('reason') or 'Không nêu'}")
                reviewer_id = auth.current_user()["id"]
                if st.button("Duyệt", key=f"approve_{item['id']}"):
                    database.update_attendance_request(item["id"], "approved", reviewer_id)
                    try:
                        start_date = _coerce_date(item.get("start_date"))
                        end_date = _coerce_date(item.get("end_date"))
                    except (KeyError, ValueError, TypeError):
                        start_date = end_date = datetime.date.today()
                    attendance_records = [
                        {
                            "student_id": item["student_id"],
                            "date": day.isoformat(),
                            "status": "excused",
                            "note": item.get("reason") or "Đơn xin phép được duyệt",
                            "marked_by_user_id": reviewer_id,
                        }
                        for day in _date_range(start_date, end_date)
                    ]
                    if attendance_records:
                        database.upsert_attendance(attendance_records)
                    st.success("Đã duyệt")
                    if hasattr(st, "rerun"):
                        st.rerun()
                    elif hasattr(st, "experimental_rerun"):
                        st.experimental_rerun()
                if st.button("Từ chối", key=f"reject_{item['id']}"):
                    database.update_attendance_request(item["id"], "rejected", auth.current_user()["id"])
                    st.success("Đã cập nhật")
                    if hasattr(st, "rerun"):
                        st.rerun()
                    elif hasattr(st, "experimental_rerun"):
                        st.experimental_rerun()


def student_view() -> None:
    st.subheader("Lịch sử chuyên cần của tôi")
    today = datetime.date.today()
    records = database.list_attendance((today - datetime.timedelta(days=30)).isoformat(), today.isoformat())
    records = [rec for rec in records if rec["student_id"] == auth.current_user()["id"]]
    df = pd.DataFrame(records)
    if not records or getattr(df, "empty", False):
        st.info("Chưa có dữ liệu")
    else:
        if hasattr(df, "__getitem__"):
            df = df.copy()
            df["status"] = df["status"].map(STATUS_LABELS).fillna(df["status"])
            st.dataframe(df[["date", "status", "note"]])
        else:
            for rec in records:
                rec["status"] = STATUS_LABELS.get(rec.get("status"), rec.get("status"))
            st.dataframe(records)

    st.subheader("Gửi đơn xin nghỉ")
    with st.form("request_form"):
        start = st.date_input("Từ ngày", today, key="req_start")
        end = st.date_input("Đến ngày", today, key="req_end")
        reason = st.text_area("Lý do")
        if st.form_submit_button("Gửi đơn"):
            if end < start:
                st.error("Ngày kết thúc không hợp lệ")
            else:
                database.submit_attendance_request(
                    student_id=auth.current_user()["id"],
                    start_date=start.isoformat(),
                    end_date=end.isoformat(),
                    reason=reason.strip(),
                )
                st.success("Đã gửi đơn xin phép")
                if hasattr(st, "rerun"):
                    st.rerun()
                elif hasattr(st, "experimental_rerun"):
                    st.experimental_rerun()

    st.subheader("Lịch sử đơn xin nghỉ")
    student_requests = [
        req
        for req in database.list_attendance_requests()
        if req.get("student_id") == auth.current_user()["id"]
    ]
    if not student_requests:
        st.info("Chưa có đơn xin nghỉ nào")
    else:
        if hasattr(pd, "DataFrame"):
            df_requests = pd.DataFrame(student_requests)
            columns = [col for col in ["start_date", "end_date", "status", "reviewed_at", "reason"] if col in df_requests.columns]
            st.dataframe(df_requests[columns])
        else:
            for req in student_requests:
                st.write(
                    f"{req.get('start_date')} → {req.get('end_date')} - {req.get('status')}"
                )


def main() -> None:
    database.ensure_database()
    st.header("Chuyên cần")
    if not ensure_logged_in():
        return
    role = auth.current_role()
    if role in ("admin", "teacher"):
        teacher_view()
    else:
        student_view()


if __name__ == "__main__":
    main()
