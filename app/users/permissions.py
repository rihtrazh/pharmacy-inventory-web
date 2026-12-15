from enum import StrEnum


class Role(StrEnum):
    PHARMACIST = "pharmacist"
    MANAGER = "manager"


class Permission(StrEnum):
    VIEW_WAREHOUSE = "view_warehouse"
    REPLENISHMENT = "replenishment"
    MANAGE_USERS = "manage_users"
    MANAGE_SETTINGS = "manage_settings"
    MANAGE_CATALOG = "manage_catalog"
    MAP_PRODUCT_CODE = "map_product_code"
    OPERATE_STOCK = "operate_stock"
    RETRY_CHECK = "retry_check"
    ACCOUNTING_EXPORT = "accounting_export"


_SHARED = {Permission.VIEW_WAREHOUSE, Permission.REPLENISHMENT}
PERMISSIONS = {
    Role.PHARMACIST: _SHARED
    | {Permission.MAP_PRODUCT_CODE, Permission.OPERATE_STOCK, Permission.RETRY_CHECK},
    Role.MANAGER: _SHARED
    | {
        Permission.MANAGE_USERS,
        Permission.MANAGE_SETTINGS,
        Permission.MANAGE_CATALOG,
        Permission.ACCOUNTING_EXPORT,
    },
}
