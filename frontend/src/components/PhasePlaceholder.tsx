interface PhasePlaceholderProps {
  title: string
  phase: string
  description: string
}

export default function PhasePlaceholder({ title, phase, description }: PhasePlaceholderProps) {
  return (
    <div className="space-y-6">
      <header>
        <h1 className="text-lg font-semibold text-zinc-100">{title}</h1>
      </header>
      <div className="card flex flex-col items-center justify-center gap-2 py-16 text-center">
        <div className="font-mono text-xs uppercase tracking-widest text-zinc-600">{phase}</div>
        <p className="max-w-md text-sm text-zinc-500">{description}</p>
      </div>
    </div>
  )
}
