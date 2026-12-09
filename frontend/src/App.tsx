/* Generated UI shell for Carpet Cleaning Booking System */
import CommandCenterModule from './modules/command_center';
import OperationalChatModule from './modules/operational_chat';
import ResidentEngineerModule from './modules/resident_engineer';
export default function App(){
  return (
    <main data-product="product">
      <h1>Carpet Cleaning Booking System</h1>
      <p>A booking and customer-record platform for a carpet cleaning business that runs on a network of 10 contractors. It captures an enquiry's customer details once (name, phone, email, service address, notes) and recognises repeat customers, then records a job booking against them — service, property/rooms, requested date and time, quoted price, and a status that moves from enquiry through quoted, booked, in progress, completed and paid. Every booking is tied to one of the 10 contractors, either by t</p>
      <CommandCenterModule />
      <OperationalChatModule />
      <ResidentEngineerModule />
    </main>
  )
}
