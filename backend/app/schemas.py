"""通用接口契约；模块字段由领域服务持有，不再为每个模块复制一份模型类。"""
from __future__ import annotations

from typing import Any, Generic, TypeVar

from pydantic import BaseModel, Field

T = TypeVar("T")


class PageResult(BaseModel, Generic[T]):
    items: list[T]
    total: int
    page: int = 1
    size: int = 20


class ActionResult(BaseModel):
    ok: bool
    message: str
    entry: dict[str, Any] | None = None


class EntryPayload(BaseModel):
    values: dict[str, Any] = Field(default_factory=dict)
    remark: str | None = None


class ActionPayload(BaseModel):
    action: str
    remark: str | None = None


class PeriodExportPayload(BaseModel):
    """资金拨付"导出账期明细"办理参数：生成工程对账核销单。"""

    file_no: str = Field(description="账期文件号，如 FN-348")
    period: str = Field(description="归属账期 YYYY-MM，按实际入账日期归期")
    team: str = Field(default="", description="签领班组")
    settlement: str = Field(default="", description="抵扣结算，缺省取到账行关联工程")
