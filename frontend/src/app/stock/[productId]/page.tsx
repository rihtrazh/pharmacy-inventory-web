import { StockDetails } from "@/features/stock/details";
export default async function Page({
  params,
}: {
  params: Promise<{ productId: string }>;
}) {
  return <StockDetails id={(await params).productId} />;
}
