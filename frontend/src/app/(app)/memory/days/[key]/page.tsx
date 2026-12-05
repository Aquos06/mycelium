import { MemorySummary } from "@/components/screens/MemorySummary";

export default async function DayPage({ params }: { params: Promise<{ key: string }> }) {
  const { key } = await params;
  return <MemorySummary period="day" id={decodeURIComponent(key)} />;
}
