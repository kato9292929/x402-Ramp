import { PipelineDiagram } from './PipelineDiagram'
import { Reveal, Section } from './Section'

export function HowItWorks() {
  return (
    <Section id="how-it-works" eyebrow="How it works" title="Six steps, one command.">
      <Reveal index={1}>
        <p className="body-lead mt-5">
          payment log (JSONL) → normalize → control → journal → export → reconcile.
        </p>
      </Reveal>

      <Reveal index={2} className="mt-12 sm:mt-16">
        <PipelineDiagram />
      </Reveal>

      <Reveal index={2}>
        <p
          className="mt-8 max-w-[620px] text-[0.95rem] leading-relaxed"
          style={{ opacity: 0.75 }}
        >
          The spend limit is enforced at the signing boundary — an over-limit payment is never
          signed.
        </p>
      </Reveal>
    </Section>
  )
}
