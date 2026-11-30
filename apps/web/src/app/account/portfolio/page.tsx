import PortfolioView from "./PortfolioView";

export const dynamic = "force-dynamic";
export const metadata = { title: "My portfolio — InvestingBuddy" };

export default async function PortfolioPage({
  searchParams,
}: {
  searchParams: Promise<{ t?: string | string[] }>;
}) {
  const { t } = await searchParams;
  return <PortfolioView initial={typeof t === "string" ? t : null} />;
}
