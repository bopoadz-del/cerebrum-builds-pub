/* Generated UI shell for Delivery Service Platform */
import CommandCenterModule from './modules/command_center';
import OperationalChatModule from './modules/operational_chat';
import ResidentEngineerModule from './modules/resident_engineer';
export default function App(){
  return (
    <main data-product="delivery-services">
      <h1>Delivery Service Platform</h1>
      <p>A delivery-service subcontractor marketplace for the Gold Coast and Brisbane, Queensland, Australia, where subcontractors self-serve a profile, a service menu, the suburbs they choose to be active in, and their own availability, and customers browse and book them by suburb + availability through the customer UI. Money is held in an AUD escrow ledger with a 30% platform split and contractor payout released only on customer sign-off; because no live payment provider was confirmed, card acquiring/e</p>
      <CommandCenterModule />
      <OperationalChatModule />
      <ResidentEngineerModule />
    </main>
  )
}
