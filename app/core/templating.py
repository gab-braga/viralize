from fastapi.templating import Jinja2Templates

from app.tools import TOOLS

from .config import APP_DIR

templates = Jinja2Templates(directory=APP_DIR / "templates")
templates.env.globals["tools"] = TOOLS
