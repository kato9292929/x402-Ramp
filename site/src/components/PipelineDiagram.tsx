import type { ReactNode } from 'react'

const INK = 'var(--color-text)'
const ACCENT = 'var(--color-accent)'

/** One stage of the pipeline: a labelled frame with a small glyph of what it does. */
function Stage({
  x,
  w = 128,
  y = 110,
  h = 86,
  title,
  children,
}: {
  x: number
  w?: number
  y?: number
  h?: number
  title: string
  children?: ReactNode
}) {
  return (
    <g>
      <rect
        x={x}
        y={y}
        width={w}
        height={h}
        rx={10}
        fill="none"
        stroke={INK}
        strokeOpacity={0.28}
        strokeWidth={1.4}
      />
      <text
        x={x + w / 2}
        y={y + 24}
        textAnchor="middle"
        fontSize={13.5}
        fontWeight={600}
        fill={INK}
      >
        {title}
      </text>
      {children}
    </g>
  )
}

export function PipelineDiagram() {
  const BOUNDARY = 591

  return (
    <div className="relative">
      <div className="-mx-5 sm:-mx-8 overflow-x-auto px-5 sm:px-8 pb-2">
        <svg
          viewBox="0 0 1120 420"
          role="img"
          aria-label="Pipeline: a payment log is normalized, then checked against a spend limit. Within the limit it is signed and continues to journal, export and monthly reconciliation. Over the limit it is never signed and never crosses the signing boundary."
          style={{ minWidth: 940, width: '100%', height: 'auto', fontFamily: 'Inter, sans-serif' }}
        >
          <defs>
            <marker
              id="head"
              markerWidth="7"
              markerHeight="7"
              refX="5.2"
              refY="3.5"
              orient="auto"
            >
              <path
                d="M1 1 L5.4 3.5 L1 6"
                fill="none"
                stroke={INK}
                strokeOpacity={0.6}
                strokeWidth="1.5"
                strokeLinecap="round"
                strokeLinejoin="round"
              />
            </marker>
          </defs>

          {/* --- the signing boundary ------------------------------------- */}
          <line
            x1={BOUNDARY}
            y1={38}
            x2={BOUNDARY}
            y2={400}
            stroke={INK}
            strokeOpacity={0.45}
            strokeWidth={1.4}
            strokeDasharray="2 7"
          />
          <rect x={BOUNDARY - 62} y={14} width={124} height={18} fill="var(--color-bg)" />
          <text
            x={BOUNDARY}
            y={28}
            textAnchor="middle"
            fontSize={11}
            fontWeight={600}
            letterSpacing={0.6}
            fill={INK}
            fillOpacity={0.6}
          >
            SIGNING BOUNDARY
          </text>

          {/* --- 1. payment log ------------------------------------------- */}
          <Stage x={8} title="payment log">
            <text x={72} y={156} textAnchor="middle" fontSize={10} fill={INK} fillOpacity={0.5}>
              JSONL
            </text>
            <g stroke={INK} strokeOpacity={0.42} strokeWidth={2.4} strokeLinecap="round">
              <line x1={36} y1={172} x2={72} y2={172} />
              <line x1={80} y1={172} x2={98} y2={172} />
              <line x1={36} y1={182} x2={64} y2={182} />
              <line x1={72} y1={182} x2={106} y2={182} />
            </g>
          </Stage>
          <line x1={142} y1={153} x2={166} y2={153} stroke={INK} strokeOpacity={0.45} strokeWidth={1.4} markerEnd="url(#head)" />

          {/* --- 2. normalize: ragged records in, aligned records out ------- */}
          <Stage x={172} title="normalize">
            <g stroke={INK} strokeOpacity={0.4} strokeWidth={2.4} strokeLinecap="round">
              <line x1={188} y1={158} x2={214} y2={158} />
              <line x1={192} y1={168} x2={210} y2={168} />
              <line x1={186} y1={178} x2={218} y2={178} />
            </g>
            <path
              d="M226 163 L234 168 L226 173"
              fill="none"
              stroke={INK}
              strokeOpacity={0.5}
              strokeWidth={1.6}
              strokeLinecap="round"
              strokeLinejoin="round"
            />
            <g stroke={INK} strokeOpacity={0.55} strokeWidth={2.4} strokeLinecap="round">
              <line x1={246} y1={158} x2={286} y2={158} />
              <line x1={246} y1={168} x2={286} y2={168} />
              <line x1={246} y1={178} x2={286} y2={178} />
            </g>
          </Stage>
          <line x1={306} y1={153} x2={330} y2={153} stroke={INK} strokeOpacity={0.45} strokeWidth={1.4} markerEnd="url(#head)" />

          {/* --- 3. control: the meter that decides ------------------------ */}
          <g>
            <rect
              x={336}
              y={84}
              width={190}
              height={138}
              rx={12}
              fill="none"
              stroke={ACCENT}
              strokeOpacity={0.75}
              strokeWidth={1.8}
            />
            <text x={431} y={112} textAnchor="middle" fontSize={15} fontWeight={700} fill={INK}>
              control
            </text>
            <text x={431} y={130} textAnchor="middle" fontSize={10} fill={INK} fillOpacity={0.55}>
              spend so far vs. limit
            </text>

            <rect x={360} y={145} width={142} height={10} rx={5} fill={INK} fillOpacity={0.1} />
            <rect x={360} y={145} width={92} height={10} rx={5} fill={ACCENT} />
            <line x1={470} y1={137} x2={470} y2={163} stroke={INK} strokeOpacity={0.75} strokeWidth={2} />
            <text x={470} y={177} textAnchor="middle" fontSize={9.5} fill={INK} fillOpacity={0.6}>
              limit
            </text>

            <text x={431} y={205} textAnchor="middle" fontSize={10} fill={INK} fillOpacity={0.55}>
              per-tx · category · cost center
            </text>
          </g>

          {/* --- within limit: crosses the boundary, gets signed ----------- */}
          <line
            x1={532}
            y1={140}
            x2={650}
            y2={140}
            stroke={INK}
            strokeOpacity={0.5}
            strokeWidth={1.6}
            markerEnd="url(#head)"
          />
          <rect x={BOUNDARY - 63} y={112} width={126} height={17} fill="var(--color-bg)" />
          <text
            x={BOUNDARY}
            y={124}
            textAnchor="middle"
            fontSize={11}
            fontWeight={600}
            fill={INK}
            fillOpacity={0.75}
          >
            within limit · signed
          </text>

          {/* --- over limit: down, and stopped short of the boundary ------- */}
          <path
            d="M431 222 L431 286"
            fill="none"
            stroke={INK}
            strokeOpacity={0.45}
            strokeWidth={1.6}
            strokeDasharray="5 5"
          />
          <text x={444} y={258} fontSize={11} fontWeight={600} fill={INK} fillOpacity={0.65}>
            over limit
          </text>

          <rect
            x={336}
            y={290}
            width={210}
            height={74}
            rx={10}
            fill="none"
            stroke={INK}
            strokeOpacity={0.4}
            strokeWidth={1.4}
            strokeDasharray="5 5"
          />
          <text x={441} y={320} textAnchor="middle" fontSize={13.5} fontWeight={600} fill={INK} fillOpacity={0.8}>
            never signed
          </text>
          <text x={441} y={343} textAnchor="middle" fontSize={13.5} fontWeight={600} fill={INK} fillOpacity={0.8}>
            never leaves
          </text>

          <path
            d="M546 327 L574 327"
            fill="none"
            stroke={INK}
            strokeOpacity={0.4}
            strokeWidth={1.6}
            strokeDasharray="5 5"
          />
          <line x1={582} y1={307} x2={582} y2={347} stroke={INK} strokeOpacity={0.85} strokeWidth={5} strokeLinecap="round" />

          {/* --- 4. journal ------------------------------------------------ */}
          <Stage x={656} title="journal">
            <g stroke={INK} strokeOpacity={0.5} strokeWidth={2} strokeLinecap="round">
              <line x1={684} y1={155} x2={756} y2={155} />
              <line x1={720} y1={155} x2={720} y2={186} />
            </g>
            <g stroke={INK} strokeOpacity={0.4} strokeWidth={2.4} strokeLinecap="round">
              <line x1={690} y1={166} x2={712} y2={166} />
              <line x1={690} y1={176} x2={706} y2={176} />
              <line x1={728} y1={166} x2={750} y2={166} />
              <line x1={728} y1={176} x2={744} y2={176} />
            </g>
          </Stage>
          <line x1={790} y1={153} x2={814} y2={153} stroke={INK} strokeOpacity={0.45} strokeWidth={1.4} markerEnd="url(#head)" />

          {/* --- 5. export ------------------------------------------------- */}
          <Stage x={820} title="export">
            <g stroke={INK} strokeOpacity={0.42} strokeWidth={1.6}>
              <rect x={850} y={150} width={68} height={36} rx={3} fill="none" />
              <line x1={850} y1={161} x2={918} y2={161} />
              <line x1={873} y1={150} x2={873} y2={186} />
              <line x1={895} y1={150} x2={895} y2={186} />
            </g>
          </Stage>
          <line x1={954} y1={153} x2={978} y2={153} stroke={INK} strokeOpacity={0.45} strokeWidth={1.4} markerEnd="url(#head)" />

          {/* --- 6. reconcile ---------------------------------------------- */}
          <Stage x={984} title="reconcile">
            <g stroke={INK} strokeOpacity={0.5} strokeWidth={5} strokeLinecap="round">
              <line x1={1018} y1={182} x2={1018} y2={166} />
              <line x1={1032} y1={182} x2={1032} y2={156} />
              <line x1={1046} y1={182} x2={1046} y2={172} />
              <line x1={1060} y1={182} x2={1060} y2={150} />
            </g>
            <line x1={1010} y1={187} x2={1070} y2={187} stroke={INK} strokeOpacity={0.3} strokeWidth={1.4} />
          </Stage>
          </svg>
      </div>
      {/* Edge fade so it is obvious the diagram scrolls on narrow screens. */}
      <div
        aria-hidden="true"
        className="pointer-events-none absolute inset-y-0 -right-5 w-14 sm:hidden"
        style={{
          background: 'linear-gradient(to right, rgba(242,242,238,0), var(--color-bg))',
        }}
      />
    </div>
  )
}
