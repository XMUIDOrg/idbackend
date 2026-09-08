"""导出接口路由（v2.0）

提供学生成果加分登记表导出功能：
  POST /api/export/student-scores    导出固定版式的成果加分登记表 Excel

Excel 特性：
  - 标题行 + 4 行多级表头（固定合并单元格）
  - 每个学生一个纵向区块，基础信息列纵向合并
  - 学术专长（L-T）/ 综合表现（U-AC）两个板块按顶层分类区分
"""
from __future__ import annotations

from datetime import datetime
from typing import Dict, Any
from urllib.parse import quote

from fastapi import APIRouter, Depends, Body
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from src.app.dependencies import get_db
from src.app import response as R
from src.services.export_service import generate_export_excel

router = APIRouter(prefix="/api/export", tags=["导出"])


@router.post("/student-scores")
async def export_student_scores(
    body: Dict[str, Any] = Body(...),
    db: AsyncSession = Depends(get_db),
):
    """导出学生成果加分登记表（固定版式 Excel）

    请求体:
      {
        "filters": {
          "major": "计算机",
          "grade": 3,
          "enrollmentYear": 2023,
          "graduationYear": 2027,
          "excludedStudentIds": [1, 2, 3]
        }
      }

    返回:
      Content-Type: application/vnd.openxmlformats-officedocument.spreadsheetml.sheet
      文件名: 成果加分登记表_YYYYMMDD_HHMMSS.xlsx
    """
    filters: Dict[str, Any] = body.get("filters", {})

    try:
        excel_bytes = await generate_export_excel(db, filters=filters)
    except Exception as e:
        return R.server_error_resp(f"导出失败: {str(e)}")

    filename = f"成果加分登记表_{datetime.now().strftime('%Y%m%d_%H%M%S')}.xlsx"
    # RFC 5987：filename* 的值必须百分号编码，否则 Starlette 以 latin-1 编码 header 时抛 UnicodeEncodeError
    filename_star = quote(filename)

    return StreamingResponse(
        excel_bytes,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{filename_star}",
        },
    )
