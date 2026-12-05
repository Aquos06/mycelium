import { MemorySummary } from "@/components/screens/MemorySummary";

export default async function WeekPage({ params }: { params: Promise<{ key: string }> }) {
  const { key } = await params;
  return <MemorySummary period="week" id={decodeURIComponent(key)} />;
}
