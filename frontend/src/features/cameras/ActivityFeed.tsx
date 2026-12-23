import type { FeedLine } from '../../api/types'
import { useStore } from '../../state/context'
import { subjectById } from '../../state/selectors'

/** One plain line per new face a camera sees, newest first. */
export function ActivityFeed() {
  const { state } = useStore()

  const describe = (line: FeedLine): string => {
    if (line.kind === 'candidate') {
      // The server ends these lines with the id of the person it may be.
      const id = line.message.split('·').pop()?.trim() ?? ''
      if (id.startsWith('QS-')) return 'Someone who may be the person in your quick look photo'
      const subject = subjectById(state, id)
      return subject ? `Someone who may be ${subject.name}` : 'Someone who may be a person you added'
    }
    if (line.kind === 'low') return 'A face too unclear to compare'
    if (line.kind === 'none') return 'A face that matched nobody you added'
    return line.message
  }

  const anyOnline = state.sources.some((s) => s.status === 'online')
  const cameraName = (id: string) => state.sources.find((s) => s.id === id)?.name ?? id

  return (
    <section aria-labelledby="feed-title" className="flex flex-col gap-3 rounded-card bg-card p-[26px]">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h2 id="feed-title" className="text-subheading">
          What the cameras are seeing
        </h2>
        {!state.connected ? (
          <span className="font-semibold text-attention-ink">Reconnecting…</span>
        ) : anyOnline ? (
          <span className="text-good">Live</span>
        ) : (
          <span className="text-quiet">No camera is live</span>
        )}
      </div>
      {state.feed.length === 0 ? (
        <p className="text-quiet">Nothing yet. Each new face a camera sees is listed here.</p>
      ) : (
        <ol className="flex flex-col">
          {state.feed.map((line) => (
            <li key={line.id} className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-4 border-t border-second py-2 first:border-t-0 sm:grid-cols-[110px_160px_minmax(0,1fr)]">
              <span className="text-quiet">{line.time}</span>
              <span className="truncate font-semibold">{cameraName(line.camera)}</span>
              <span className="col-span-2 sm:col-span-1">{describe(line)}</span>
            </li>
          ))}
        </ol>
      )}
    </section>
  )
}
