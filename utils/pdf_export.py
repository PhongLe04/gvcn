import tempfile
from pathlib import Path
from typing import Dict, Iterable, List, Optional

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

        def savefig(self, path):
            Path(path).touch()

    class _FakeMatplotlib:
        def subplots(self, *_args, **_kwargs):
            return _FakeFigure(), _FakeAxes()

        def close(self, *_args, **_kwargs):
            return None

    plt = _FakeMatplotlib()  # type: ignore

try:
    from fpdf import FPDF  # type: ignore
except Exception:  # pragma: no cover
    class FPDF:  # type: ignore
        def __init__(self, *_, **__):
            self._buffer = []

        def set_auto_page_break(self, *_, **__):
            return None

        def add_font(self, *_, **__):
            return None

        def set_font(self, *_, **__):
            return None

        def set_font_size(self, *_):
            return None

        def add_page(self):
            return None

        def cell(self, *_args, **_kwargs):
            return None

        def ln(self, *_args, **_kwargs):
            return None

        def image(self, *_args, **_kwargs):
            return None

        def set_y(self, *_args, **_kwargs):
            return None

        def page_no(self):
            return 1

        def output(self, path):
            Path(path).touch()

FONT_PATH = (Path(__file__).resolve().parent / "../assets/DejaVuSans.ttf").resolve()


class ReportPDF(FPDF):
    def __init__(self, title: str):
        super().__init__(orientation="P", unit="mm", format="A4")
        self.title = title
        self.set_auto_page_break(auto=True, margin=15)

    def header(self) -> None:  # noqa: D401
        self.set_font("Helvetica", "B", 14)
        self.cell(0, 10, "Trường THPT Demo", ln=True)
        self.set_font("Helvetica", size=12)
        self.cell(0, 10, self.title, ln=True)
        self.ln(5)

    def footer(self) -> None:  # noqa: D401
        self.set_y(-15)
        self.set_font("Helvetica", size=8)
        self.cell(0, 10, f"Trang {self.page_no()}", align="C")


def _set_font(pdf: ReportPDF) -> None:
    if FONT_PATH.exists():
        pdf.add_font("DejaVu", "", str(FONT_PATH), uni=True)
        pdf.set_font("DejaVu", size=11)
    else:
        pdf.set_font("Helvetica", size=11)


def export_student_transcript(student: Dict[str, str], scores: Dict[str, float], attendance_rate: float, output_path: Path) -> Path:
    pdf = ReportPDF("Bảng điểm cá nhân")
    pdf.add_page()
    _set_font(pdf)

    pdf.cell(0, 10, f"Học sinh: {student.get('full_name')} ({student.get('class_name')})", ln=True)
    pdf.cell(0, 10, f"Mã học sinh: {student.get('student_code')}", ln=True)
    pdf.cell(0, 10, f"Tỉ lệ chuyên cần: {attendance_rate:.1f}%", ln=True)
    pdf.ln(5)

    pdf.set_font_size(12)
    pdf.cell(0, 10, "Điểm chi tiết", ln=True)
    pdf.set_font_size(11)
    for label, value in scores.items():
        pdf.cell(0, 8, f"- {label}: {value}", ln=True)

    pdf.output(str(output_path))
    return output_path


def export_attendance_summary(records: List[Dict[str, str]], output_path: Path) -> Path:
    pdf = ReportPDF("Tổng hợp chuyên cần")
    pdf.add_page()
    _set_font(pdf)

    pdf.cell(0, 10, "Bảng chuyên cần", ln=True)
    pdf.ln(3)
    pdf.set_font_size(10)
    pdf.cell(40, 8, "Ngày", border=1)
    pdf.cell(50, 8, "Học sinh", border=1)
    pdf.cell(30, 8, "Lớp", border=1)
    pdf.cell(30, 8, "Trạng thái", border=1, ln=True)

    for rec in records:
        pdf.cell(40, 8, rec.get("date", ""), border=1)
        pdf.cell(50, 8, rec.get("full_name", "")[:25], border=1)
        pdf.cell(30, 8, rec.get("class_name", ""), border=1)
        pdf.cell(30, 8, rec.get("status", ""), border=1, ln=True)

    pdf.output(str(output_path))
    return output_path


def export_chart(chart_data: Dict[str, Iterable[float]], title: str) -> Path:
    fig, ax = plt.subplots(figsize=(6, 3))
    ax.bar(list(chart_data.keys()), list(chart_data.values()))
    ax.set_title(title)
    ax.set_ylabel("Điểm")
    tmp_file = Path(tempfile.mktemp(suffix=".png"))
    fig.tight_layout()
    fig.savefig(tmp_file)
    plt.close(fig)
    return tmp_file


def export_quiz_analysis(quiz_stats: List[Dict[str, float]], output_path: Path) -> Path:
    pdf = ReportPDF("Phân tích kết quả bài kiểm tra")
    pdf.add_page()
    _set_font(pdf)

    pdf.cell(0, 10, "Hiệu suất theo chương", ln=True)

    chart_map = {f"Ch {item['chapter']}": item.get("accuracy", 0) * 100 for item in quiz_stats}
    if chart_map:
        chart_path = export_chart(chart_map, "Tỉ lệ đúng (%)")
        pdf.image(str(chart_path), w=170)
        chart_path.unlink(missing_ok=True)

    pdf.ln(5)
    pdf.set_font_size(10)
    for item in quiz_stats:
        pdf.cell(0, 8, f"Chương {item['chapter']} - {item['question_type']}: {item['accuracy']*100:.1f}% chính xác", ln=True)

    pdf.output(str(output_path))
    return output_path
