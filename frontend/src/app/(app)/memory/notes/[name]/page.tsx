import { MemoryNote } from "@/components/screens/MemoryNote";

export default async function NotePage({ params }: { params: Promise<{ name: string }> }) {
  const { name } = await params;
  return <MemoryNote name={decodeURIComponent(name)} />;
}
