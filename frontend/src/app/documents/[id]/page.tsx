import { DocumentCard } from "@/features/documents/journal";
export default async function Page({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  return <DocumentCard id={(await params).id} />;
}
