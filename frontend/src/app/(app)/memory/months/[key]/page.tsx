import { MemorySummary } from "@/components/screens/MemorySummary";

export default async function MonthPage({ params }: { params: Promise<{ key: string }> }) {
  const { key } = await params;
  return <MemorySummary period="month" id={decodeURIComponent(key)} />;
}
