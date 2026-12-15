# Импорты ORM-моделей для регистрации в Base.metadata
from app.cash import models as cash_models  # noqa: F401
from app.catalog import models as catalog_models  # noqa: F401
from app.documents import models as document_models  # noqa: F401
from app.marking import models as marking_models  # noqa: F401
from app.receipts import models as receipt_models  # noqa: F401
from app.stock.models import WarehouseSettings as WarehouseSettings
from app.users.models import User as User
