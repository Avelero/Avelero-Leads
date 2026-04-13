import { notFound } from "next/navigation";
import { getCompanyById, getCampaignsByCompany, getContactsByCompany } from "@/lib/queries";
import { CompanyDetail } from "@/components/company-detail";

export default async function CompanyDetailPage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = await params;
  const [company, campaigns, contacts] = await Promise.all([
    getCompanyById(id),
    getCampaignsByCompany(id),
    getContactsByCompany(id),
  ]);
  if (!company) notFound();
  return (
    <CompanyDetail
      company={company}
      campaigns={campaigns}
      contacts={contacts}
      backUrl="/companies"
    />
  );
}
