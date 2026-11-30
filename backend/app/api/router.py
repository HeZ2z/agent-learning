"""API 顶层路由器，聚合各模块的子路由。"""

from fastapi import APIRouter

from app.api.routes.agent_collab import router as agent_collab_router
from app.api.routes.agent_runtime import router as agent_runtime_router
from app.api.routes.health import router as health_router
from app.api.routes.identity import router as identity_router
from app.api.routes.learning_sessions import router as learning_sessions_router
from app.api.routes.material_session import router as material_session_router
from app.api.routes.materials import router as materials_router
from app.api.routes.node_conversation import router as node_conversation_router
from app.api.routes.practice import router as practice_router
from app.api.routes.users import router as users_router
from app.api.routes.governance import router as governance_router
from app.api.routes.internal_agent_tools import router as internal_agent_tools_router
from app.api.routes.resource_studio import router as resource_studio_router
from app.api.routes.workspace import router as workspace_router

# 主路由器，挂载在 /api/v1 前缀下
api_router = APIRouter()
api_router.include_router(agent_collab_router, tags=["agent-collab"])
api_router.include_router(agent_runtime_router, tags=["agent-runtime"])
api_router.include_router(health_router, tags=["health"])
api_router.include_router(identity_router, tags=["identity"])
api_router.include_router(users_router, tags=["users"])
api_router.include_router(learning_sessions_router, tags=["learning-sessions"])
api_router.include_router(materials_router, tags=["materials"])
api_router.include_router(material_session_router, tags=["material-session"])
api_router.include_router(node_conversation_router, tags=["node-conversation"])
api_router.include_router(practice_router, tags=["practice"])
api_router.include_router(governance_router, tags=["agent-team"])
api_router.include_router(resource_studio_router, tags=["resource-studio"])
api_router.include_router(workspace_router, tags=["workspace"])

# 内部 Agent runtime API：挂在根路径 /internal 下，不出现在公开 OpenAPI 文档中。
internal_router = APIRouter()
internal_router.include_router(internal_agent_tools_router)
