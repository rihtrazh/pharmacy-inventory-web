import { PrintDocument } from "@/features/printing/print";
export default async function Page({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = await params;
  return <PrintDocument id={id} />;
}
