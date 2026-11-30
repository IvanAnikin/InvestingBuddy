import HoldingDetail from "./HoldingDetail";

export const dynamic = "force-dynamic";
export const metadata = { title: "Position — InvestingBuddy" };

export default async function HoldingPage({ params }: { params: Promise<{ tradeId: string }> }) {
  const { tradeId } = await params;
  return <HoldingDetail tradeId={tradeId} />;
}
