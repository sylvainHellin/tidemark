/* The list's empty state. (The list is views/LibraryView.tsx, its month board components/board.tsx.) */

export function LessonsEmptyHowto() {
  return (
    <div className="mx-auto max-w-lg py-16 text-center text-[13px] leading-relaxed text-muted-foreground">
      <p className="mb-2 text-[15px] font-semibold tracking-[-0.01em] text-foreground">No pages yet</p>
      <p className="mb-2">The list shows the .html pages under the server's roots.</p>
      <p>
        Ask any agent for a lesson: <code className="rounded-[4px] bg-foreground/[0.05] px-1.5 py-0.5 font-mono text-xs">tutor me on …</code>. The tutor skill files it here.
      </p>
      <p className="mt-2">Started inside a repo that a vault project note names, the lesson is linked to that project. Link more later from the lesson's bar.</p>
    </div>
  )
}
