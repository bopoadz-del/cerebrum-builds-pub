/* Generated UI shell for Executive Programs */
import CommandCenterModule from './modules/command_center';
import OperationalChatModule from './modules/operational_chat';
import ResidentEngineerModule from './modules/resident_engineer';
export default function App(){
  return (
    <main data-product="education">
      <h1>Executive Programs</h1>
      <p>A generic, content-free executive-programs engine: a program kernel (schema, calendar, rubric, modes, prompts, export) that holds only structure, with every track's names, themes, readings, cases, decision questions, deliverables and rubric wording living in YAML domain packs read at run time under track.v1. It serves program owners and faculty who run multi-term, multi-track executive education — the kernel ships as the program_engine Store block, the COO and CEO packs (16 weeks, nine hours a w</p>
      <CommandCenterModule />
      <OperationalChatModule />
      <ResidentEngineerModule />
    </main>
  )
}
