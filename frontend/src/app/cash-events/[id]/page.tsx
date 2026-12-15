import { CashCard } from "@/features/cash/detail";
export default async function Page({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  return <CashCard id={(await params).id} />;
}
