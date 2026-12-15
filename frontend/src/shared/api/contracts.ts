import type { components } from "./generated";
import type { z } from "zod";
import {
  profileSchema,
  productSchema,
  supplierSchema,
  employeeSchema,
  settingsSchema,
  balanceSchema,
  documentSchema,
} from "./schemas";
// Compile-time checks keep validated response models compatible with OpenAPI.
export const contracts = {
  profile: profileSchema satisfies z.ZodType<components["schemas"]["Profile"]>,
  product: productSchema satisfies z.ZodType<
    components["schemas"]["ProductRead"]
  >,
  supplier: supplierSchema satisfies z.ZodType<
    components["schemas"]["SupplierRead"]
  >,
  employee: employeeSchema satisfies z.ZodType<
    components["schemas"]["UserRead"]
  >,
  settings: settingsSchema satisfies z.ZodType<
    components["schemas"]["PointSettings"]
  >,
  balance: balanceSchema satisfies z.ZodType<components["schemas"]["Balance"]>,
  document: documentSchema satisfies z.ZodType<
    components["schemas"]["DocumentRead"]
  >,
};
