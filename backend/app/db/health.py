"""数据库连接健康检查工具。"""

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session


def check_database_connection(session: Session) -> tuple[bool, str]:
    """执行 SELECT 1 验证数据库连接是否正常。

    Returns:
        (True, "ok") 若连接正常，否则 (False, 异常类名)。
    """
    try:
        session.execute(text("SELECT 1"))
    except SQLAlchemyError as exc:
        return False, exc.__class__.__name__
    return True, "ok"
