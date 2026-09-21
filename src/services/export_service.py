"""学生成果加分登记表导出服务（v2.0）

使用 openpyxl 生成固定版式的「信息学院推荐免试攻读硕士学位研究生成果加分登记表」，
与参考样例保持一致：
  - 标题行 + 4 行多级表头（固定合并单元格）
  - 每个学生一个纵向区块，基础信息列纵向合并
  - 两个独立的加分列表（学术专长 L-T / 综合表现 U-AC）按顶层分类区分

数据映射（后端模型可用字段有限，缺失字段留空）：
  - 序号=自动编号；姓名=full_name；学号=username 前缀；所在专业=major；联系电话=phone
  - 项目=template_name（已通过的申请）；自评加分=apply_score；学院核定加分=gain_score
  - 系 / 性别 / 身份证号 / CET4 / CET6 / 推免绩点 / 换算成绩 / 获奖时间 / 奖项级别
    / 个人或集体 / 第几作者 / 加分依据 / 综合成绩 / 排名 等字段后端暂无数据源，留空。

设计决策：
  - 两个板块按「顶层分类」区分：sort_order 最小的顶层分类归入学术专长（L-T），
    次之的顶层分类归入综合表现（U-AC）。若分类树顶层顺序与预期不符，调整 sort_order 即可。
"""
from __future__ import annotations

import io
from decimal import Decimal
from typing import Dict, Any, List, Optional, Tuple

from openpyxl import Workbook
from openpyxl.styles import (
    Font, Alignment, Border, Side,
)
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.models import User, TemplateCategory
from src.models.application import Application, ApplicationStatus


# ════════════════════════════════════════════════════════════════════════
# 常量
# ════════════════════════════════════════════════════════════════════════

TITLE = "信息学院推荐免试攻读硕士学位研究生成果加分登记表"

# 列号常量（1 起）
COL_SEQ = 1           # A  序号
COL_DEPT = 2          # B  系
COL_MAJOR = 3         # C  所在专业
COL_STUDENT_ID = 4    # D  学号
COL_NAME = 5          # E  姓名
COL_GENDER = 6        # F  性别
COL_ID_CARD = 7       # G  身份证号码
COL_CET4 = 8          # H  CET4成绩
COL_CET6 = 9          # I  CET6成绩
COL_GPA = 10          # J  推免绩点(满分4分)
COL_CONVERTED = 11    # K  换算后的成绩(满分100分)

# 学术专长（L-T）
COL_ACD_PROJECT = 12  # L  项目
COL_ACD_TIME = 13     # M  获奖时间
COL_ACD_LEVEL = 14    # N  奖项级别
COL_ACD_TYPE = 15     # O  个人或集体奖项
COL_ACD_AUTHOR = 16   # P  集体奖项中第几作者/参赛者
COL_ACD_SELF = 17     # Q  自评加分
COL_ACD_BASIS = 18    # R  加分依据
COL_ACD_SCORE = 19    # S  学院核定加分
COL_ACD_TOTAL = 20    # T  学院核定总分

# 综合表现（U-AC）
COL_PERF_PROJECT = 21  # U  项目
COL_PERF_TIME = 22     # V  获奖时间
COL_PERF_LEVEL = 23    # W  奖项级别
COL_PERF_TYPE = 24     # X  个人或集体奖项
COL_PERF_AUTHOR = 25   # Y  集体奖项中第几作者/参赛者
COL_PERF_SELF = 26     # Z  自评加分
COL_PERF_BASIS = 27    # AA 加分依据
COL_PERF_SCORE = 28    # AB 学院核定加分
COL_PERF_TOTAL = 29    # AC 学院核定总分

COL_ASSESS_TOTAL = 30  # AD 考核综合成绩总分
COL_FINAL_SCORE = 31   # AE 综合成绩
COL_FINAL_RANK = 32    # AF 综合成绩排名
COL_MAJOR_RANK = 33    # AG 专业成绩排名
COL_RANK_COUNT = 34    # AH 排名人数
COL_PHONE = 35         # AI 学生联系电话

COL_LAST = COL_PHONE   # 最后一列（AI）

# 表头行数（标题 1 行 + 表头 3 行 = 数据从第 5 行开始）
HEADER_ROWS = 4
DATA_START_ROW = HEADER_ROWS + 1


# ════════════════════════════════════════════════════════════════════════
# 样式常量（与参考样例一致：宋体 11，无底色，黑色细边框）
# ════════════════════════════════════════════════════════════════════════

TITLE_FONT = Font(name="方正小标宋简体", size=11)
HEADER_FONT = Font(name="宋体", size=11)
DATA_FONT = Font(name="宋体", size=11)
THIN_BORDER = Border(
    left=Side(style="thin", color="000000"),
    right=Side(style="thin", color="000000"),
    top=Side(style="thin", color="000000"),
    bottom=Side(style="thin", color="000000"),
)
CENTER_ALIGN = Alignment(horizontal="center", vertical="center", wrap_text=True)

# 列宽（参考样例显式设置的宽度 + 其余列给可读的默认值）
COL_WIDTHS: Dict[int, float] = {
    COL_SEQ: 9,
    COL_DEPT: 12,
    COL_MAJOR: 14,
    COL_STUDENT_ID: 16,
    COL_NAME: 10,
    COL_GENDER: 6,
    COL_ID_CARD: 22.9,
    COL_CET4: 9,
    COL_CET6: 9,
    COL_GPA: 11,
    COL_CONVERTED: 14.4,
    COL_ACD_PROJECT: 22,
    COL_ACD_TIME: 12,
    COL_ACD_LEVEL: 14,
    COL_ACD_TYPE: 10,
    COL_ACD_AUTHOR: 12,
    COL_ACD_SELF: 9,
    COL_ACD_BASIS: 14,
    COL_ACD_SCORE: 9,
    COL_ACD_TOTAL: 9,
    COL_PERF_PROJECT: 37.2,
    COL_PERF_TIME: 14.6,
    COL_PERF_LEVEL: 9,
    COL_PERF_TYPE: 10,
    COL_PERF_AUTHOR: 10,
    COL_PERF_SELF: 9,
    COL_PERF_BASIS: 38,
    COL_PERF_SCORE: 20.1,
    COL_PERF_TOTAL: 9,
    COL_ASSESS_TOTAL: 9,
    COL_FINAL_SCORE: 18.2,
    COL_FINAL_RANK: 9,
    COL_MAJOR_RANK: 9,
    COL_RANK_COUNT: 9,
    COL_PHONE: 19.6,
}


# ════════════════════════════════════════════════════════════════════════
# 工具函数
# ════════════════════════════════════════════════════════════════════════

def _to_number(value) -> Any:
    """Decimal/数值 → float（用于写入 Excel 单元格），None → 空字符串"""
    if value is None:
        return ""
    return float(value)


def _merge_vertical(ws: Worksheet, start_row: int, end_row: int, col: int) -> None:
    """纵向合并某列的 [start_row, end_row] 区间（单行时跳过）。"""
    if end_row > start_row:
        ws.merge_cells(
            start_row=start_row, start_column=col,
            end_row=end_row, end_column=col,
        )


def _apply_grid_style(
    ws: Worksheet,
    min_row: int,
    min_col: int,
    max_row: int,
    max_col: int,
) -> None:
    """对指定区域应用细边框 + 居中对齐 + 数据字体。"""
    for r in range(min_row, max_row + 1):
        for c in range(min_col, max_col + 1):
            cell = ws.cell(row=r, column=c)
            cell.border = THIN_BORDER
            cell.font = DATA_FONT
            cell.alignment = CENTER_ALIGN


# ════════════════════════════════════════════════════════════════════════
# 分类树映射
# ════════════════════════════════════════════════════════════════════════

def _build_category_maps(
    categories: List[TemplateCategory],
) -> Tuple[Dict[int, int], Optional[int], Optional[int]]:
    """构建分类 → 顶层分类映射，并确定学术专长 / 综合表现对应的顶层分类 ID。

    Returns:
        (root_map, academic_root_id, performance_root_id)
        - root_map: {category_id: root_id}，root_id 为该分类的最顶层祖先
        - academic_root_id: sort_order 最小的顶层分类（归入学术专长 L-T）
        - performance_root_id: sort_order 次小的顶层分类（归入综合表现 U-AC）
    """
    cat_map: Dict[int, TemplateCategory] = {c.id: c for c in categories}

    def find_root(cat_id: Optional[int]) -> Optional[int]:
        current = cat_id
        seen = set()
        while current is not None:
            if current in seen:  # 防御循环引用
                return None
            seen.add(current)
            cat = cat_map.get(current)
            if cat is None:
                return None
            if cat.parent_id is None:
                return cat.id
            current = cat.parent_id
        return None

    root_map = {cat_id: find_root(cat_id) for cat_id in cat_map}

    # 顶层分类（parent_id is None），按 sort_order、id 排序
    roots = [c for c in categories if c.parent_id is None]
    roots.sort(key=lambda c: ((c.sort_order if c.sort_order is not None else 0), c.id))

    academic_root_id = roots[0].id if roots else None
    performance_root_id = roots[1].id if len(roots) > 1 else None
    return root_map, academic_root_id, performance_root_id


def _section_of(
    category_id: Optional[int],
    root_map: Dict[int, int],
    performance_root_id: Optional[int],
) -> str:
    """判断申请所属板块。

    规则：顶层分类 == 综合表现顶层 → "performance"，其余（含 NULL 分类、超出两个顶层）
    一律归入 "academic"，避免数据丢失。
    """
    root = root_map.get(category_id) if category_id is not None else None
    if performance_root_id is not None and root == performance_root_id:
        return "performance"
    return "academic"


# ════════════════════════════════════════════════════════════════════════
# Excel 生成器
# ════════════════════════════════════════════════════════════════════════

class ExportService:
    """学生成果加分登记表导出服务"""

    @staticmethod
    async def export_students(
        db: AsyncSession,
        *,
        filters: Dict[str, Any],
    ) -> io.BytesIO:
        """生成固定版式的登记表 Excel，返回 BytesIO 流。

        Args:
            db: 数据库会话
            filters: 筛选条件 {major, grade, enrollmentYear, graduationYear, excludedStudentIds}
        """
        # 1. 加载分类树，确定学术专长 / 综合表现顶层分类
        result = await db.execute(
            select(TemplateCategory).where(
                TemplateCategory.is_active == True,
                TemplateCategory.is_deleted == False,
            ).order_by(
                TemplateCategory.parent_id.nulls_first(),
                TemplateCategory.sort_order.asc(),
                TemplateCategory.id.asc(),
            )
        )
        all_categories = list(result.scalars().all())
        root_map, _academic_root_id, performance_root_id = _build_category_maps(all_categories)

        # 2. 查询学生
        users = await ExportService._query_students(db, filters)

        # 3. 查询已通过（PASSED）的申请
        user_ids = [u.id for u in users]
        applications = await ExportService._query_passed_applications(db, user_ids)

        # 按用户分组，并拆分为学术专长 / 综合表现两个列表
        apps_by_user: Dict[int, Tuple[List[Application], List[Application]]] = {}
        for app in applications:
            academic, performance = apps_by_user.setdefault(app.user_id, ([], []))
            if _section_of(app.category_id, root_map, performance_root_id) == "performance":
                performance.append(app)
            else:
                academic.append(app)

        # 4. 生成 Excel
        wb = Workbook()
        ws = wb.active
        ws.title = "成果加分登记表"

        ExportService._apply_column_widths(ws)
        ExportService._write_headers(ws)
        last_row = ExportService._write_data(ws, users, apps_by_user)

        # 5. 全局网格样式（表头 + 数据区）+ 标题字体
        _apply_grid_style(ws, 1, COL_SEQ, last_row, COL_LAST)
        for col in range(COL_SEQ, COL_LAST + 1):
            ws.cell(row=1, column=col).font = TITLE_FONT
        ws.row_dimensions[1].height = 30
        ws.row_dimensions[HEADER_ROWS].height = 72

        # 6. 输出到 BytesIO
        output = io.BytesIO()
        wb.save(output)
        output.seek(0)
        return output

    @staticmethod
    async def _query_students(
        db: AsyncSession,
        filters: Dict[str, Any],
    ) -> List[User]:
        """根据筛选条件查询学生列表。"""
        query = select(User).where(User.status == "active")

        if filters.get("major"):
            query = query.where(User.major.ilike(f"%{filters['major']}%"))
        if filters.get("grade") is not None:
            query = query.where(User.grade == filters["grade"])
        if filters.get("enrollmentYear") is not None:
            query = query.where(User.enrollment_year == filters["enrollmentYear"])
        if filters.get("graduationYear") is not None:
            query = query.where(User.graduation_year == filters["graduationYear"])

        query = query.order_by(User.id.asc())
        result = await db.execute(query)
        users = list(result.scalars().all())

        # 过滤排除的学生 ID
        excluded_ids: List[int] = filters.get("excludedStudentIds", [])
        if excluded_ids:
            excluded_set = set(excluded_ids)
            users = [u for u in users if u.id not in excluded_set]

        return users

    @staticmethod
    async def _query_passed_applications(
        db: AsyncSession,
        user_ids: List[int],
    ) -> List[Application]:
        """查询指定学生已通过的申请。"""
        if not user_ids:
            return []
        result = await db.execute(
            select(Application)
            .where(
                Application.user_id.in_(user_ids),
                Application.status == ApplicationStatus.PASSED.value,
            )
            .order_by(Application.user_id.asc(), Application.id.asc())
        )
        return list(result.scalars().all())

    @staticmethod
    def _apply_column_widths(ws: Worksheet) -> None:
        """设置列宽。"""
        for col, width in COL_WIDTHS.items():
            ws.column_dimensions[get_column_letter(col)].width = width

    @staticmethod
    def _write_headers(ws: Worksheet) -> None:
        """写入标题行 + 4 行多级表头（含固定合并单元格）。

        表头结构（与参考样例一致）：
          - R1：标题（A1:AI1）
          - R2：顶层列（序号/系/专业/学号/姓名/性别/身份证/CET4/CET6 纵向 A2:A4..I2:I4；
                学业综合成绩 J2:K3；考核综合成绩 L2:AD2；
                综合成绩/排名/人数/电话 AE2:AE4..AI2:AI4）
          - R3：学术专长 L3:S3；综合表现 U3:AB3；考核综合成绩总分 AD3:AD4
          - R4：叶子列名
        """
        # (单元格行, 单元格列, 文本, 合并区域(start_row, start_col, end_row, end_col) 或 None)
        header_cells = [
            # 标题
            (1, COL_SEQ, TITLE, (1, COL_SEQ, 1, COL_LAST)),
            # 第 2 行（基础信息纵向合并至第 4 行）
            (2, COL_SEQ, "序号", (2, COL_SEQ, 4, COL_SEQ)),
            (2, COL_DEPT, "系", (2, COL_DEPT, 4, COL_DEPT)),
            (2, COL_MAJOR, "所在专业", (2, COL_MAJOR, 4, COL_MAJOR)),
            (2, COL_STUDENT_ID, "学号", (2, COL_STUDENT_ID, 4, COL_STUDENT_ID)),
            (2, COL_NAME, "姓名", (2, COL_NAME, 4, COL_NAME)),
            (2, COL_GENDER, "性别", (2, COL_GENDER, 4, COL_GENDER)),
            (2, COL_ID_CARD, "身份证号码", (2, COL_ID_CARD, 4, COL_ID_CARD)),
            (2, COL_CET4, "CET4成绩", (2, COL_CET4, 4, COL_CET4)),
            (2, COL_CET6, "CET6成绩", (2, COL_CET6, 4, COL_CET6)),
            (2, COL_GPA, "学业综合成绩（80%）", (2, COL_GPA, 3, COL_CONVERTED)),
            (2, COL_ACD_PROJECT, "考核综合成绩（20%）", (2, COL_ACD_PROJECT, 2, COL_ASSESS_TOTAL)),
            (2, COL_FINAL_SCORE, "综合成绩", (2, COL_FINAL_SCORE, 4, COL_FINAL_SCORE)),
            (2, COL_FINAL_RANK, "综合成绩排名", (2, COL_FINAL_RANK, 4, COL_FINAL_RANK)),
            (2, COL_MAJOR_RANK, "专业成绩排名", (2, COL_MAJOR_RANK, 4, COL_MAJOR_RANK)),
            (2, COL_RANK_COUNT, "排名人数", (2, COL_RANK_COUNT, 4, COL_RANK_COUNT)),
            (2, COL_PHONE, "学生联系电话", (2, COL_PHONE, 4, COL_PHONE)),
            # 第 3 行
            (3, COL_ACD_PROJECT, "学术专长成绩（12%）", (3, COL_ACD_PROJECT, 3, COL_ACD_SCORE)),
            (3, COL_PERF_PROJECT, "综合表现加分（8%）", (3, COL_PERF_PROJECT, 3, COL_PERF_SCORE)),
            (3, COL_ASSESS_TOTAL, "考核综合成绩总分", (3, COL_ASSESS_TOTAL, 4, COL_ASSESS_TOTAL)),
            # 第 4 行（叶子列名）
            (4, COL_GPA, "推免绩点(满分4分)", None),
            (4, COL_CONVERTED, "换算后的成绩\n(满分100分)", None),
            (4, COL_ACD_PROJECT, "项目（请填写全称，勿用简称）", None),
            (4, COL_ACD_TIME, "获奖时间（奖状或公示材料落款时间）", None),
            (4, COL_ACD_LEVEL, "奖项级别", None),
            (4, COL_ACD_TYPE, "个人或集体奖项", None),
            (4, COL_ACD_AUTHOR, "集体奖项中第几作者/参赛者", None),
            (4, COL_ACD_SELF, "自评加分", None),
            (4, COL_ACD_BASIS, "加分依据", None),
            (4, COL_ACD_SCORE, "学院核定加分", None),
            (4, COL_ACD_TOTAL, "学院核定总分", None),
            (4, COL_PERF_PROJECT, "项目", None),
            (4, COL_PERF_TIME, "获奖时间", None),
            (4, COL_PERF_LEVEL, "奖项级别", None),
            (4, COL_PERF_TYPE, "个人或集体奖项", None),
            (4, COL_PERF_AUTHOR, "集体奖项中第几作者/参赛者", None),
            (4, COL_PERF_SELF, "自评加分", None),
            (4, COL_PERF_BASIS, "加分依据", None),
            (4, COL_PERF_SCORE, "学院核定加分", None),
            (4, COL_PERF_TOTAL, "学院核定总分", None),
        ]

        for row, col, value, merge in header_cells:
            cell = ws.cell(row=row, column=col, value=value)
            cell.font = HEADER_FONT
            cell.alignment = CENTER_ALIGN
            cell.border = THIN_BORDER
            if merge is not None:
                ws.merge_cells(
                    start_row=merge[0], start_column=merge[1],
                    end_row=merge[2], end_column=merge[3],
                )

    @staticmethod
    def _write_data(
        ws: Worksheet,
        users: List[User],
        apps_by_user: Dict[int, Tuple[List[Application], List[Application]]],
    ) -> int:
        """写入学生数据区块，返回最后一行行号。

        每个学生占用一个纵向区块（行数 = max(学术专长条数, 综合表现条数, 1)）：
          - 基础信息列（A-I）+ J/K + T/AC/AD + AE-AI 纵向合并
          - 学术专长逐行写入 L-T，综合表现逐行写入 U-AC
        """
        row = DATA_START_ROW
        for seq, user in enumerate(users, start=1):
            academic, performance = apps_by_user.get(user.id, ([], []))
            block_rows = max(len(academic), len(performance), 1)
            end_row = row + block_rows - 1

            # ── 基础信息（A-I）──
            student_id = User.extract_student_id(user.username or "") or ""
            basic_values = {
                COL_SEQ: seq,
                COL_DEPT: "",                        # 系：无数据源，留空
                COL_MAJOR: user.major or "",
                COL_STUDENT_ID: student_id,
                COL_NAME: user.full_name or "",
                COL_GENDER: "",                      # 性别：无数据源，留空
                COL_ID_CARD: "",                     # 身份证：无数据源，留空
                COL_CET4: "",                        # CET4：无数据源，留空
                COL_CET6: "",                        # CET6：无数据源，留空
            }
            for col, value in basic_values.items():
                ws.cell(row=row, column=col, value=value)

            # 联系电话
            ws.cell(row=row, column=COL_PHONE, value=user.phone or "")

            # 基础信息列 + 学业成绩（J/K）纵向合并
            for col in range(COL_SEQ, COL_CET6 + 1):
                _merge_vertical(ws, row, end_row, col)
            _merge_vertical(ws, row, end_row, COL_GPA)
            _merge_vertical(ws, row, end_row, COL_CONVERTED)

            # ── 学术专长（L-T）──
            for i, app in enumerate(academic):
                r = row + i
                ws.cell(row=r, column=COL_ACD_PROJECT, value=app.template_name or "")
                ws.cell(row=r, column=COL_ACD_SELF, value=_to_number(app.apply_score))
                ws.cell(row=r, column=COL_ACD_SCORE, value=_to_number(app.gain_score))

            # ── 综合表现（U-AC）──
            for i, app in enumerate(performance):
                r = row + i
                ws.cell(row=r, column=COL_PERF_PROJECT, value=app.template_name or "")
                ws.cell(row=r, column=COL_PERF_SELF, value=_to_number(app.apply_score))
                ws.cell(row=r, column=COL_PERF_SCORE, value=_to_number(app.gain_score))

            # ── 学院核定总分 / 考核综合成绩总分 ──
            academic_total = sum((a.gain_score for a in academic), Decimal("0"))
            performance_total = sum((a.gain_score for a in performance), Decimal("0"))
            assess_total = academic_total + performance_total

            ws.cell(row=row, column=COL_ACD_TOTAL, value=_to_number(academic_total))
            ws.cell(row=row, column=COL_PERF_TOTAL, value=_to_number(performance_total))
            ws.cell(row=row, column=COL_ASSESS_TOTAL, value=_to_number(assess_total))

            # 汇总列（T / AC / AD）+ 综合成绩/排名/电话（AE-AI）纵向合并
            for col in (
                COL_ACD_TOTAL, COL_PERF_TOTAL, COL_ASSESS_TOTAL,
                COL_FINAL_SCORE, COL_FINAL_RANK, COL_MAJOR_RANK, COL_RANK_COUNT, COL_PHONE,
            ):
                _merge_vertical(ws, row, end_row, col)

            row = end_row + 1

        return row - 1


# ════════════════════════════════════════════════════════════════════════
# 便捷函数
# ════════════════════════════════════════════════════════════════════════

async def generate_export_excel(
    db: AsyncSession,
    filters: Dict[str, Any],
) -> io.BytesIO:
    """便捷函数：生成成果加分登记表 Excel 并返回 BytesIO。"""
    return await ExportService.export_students(db, filters=filters)
