import type { BotId, JobEvent } from '../api/types'

export type StepStatus = 'running' | 'done' | 'failed'
export type Step =
  | { kind: 'plan' | 'compose'; status: StepStatus }
  | { kind: 'tool'; bot_id: BotId; tool_id: string; status: StepStatus }
  | { kind: 'bot'; bot_id: BotId; tool_id?: string; status: StepStatus }

// Folds the job's SSE events into one row per phase: plan, each bot asked, compose.
export function buildSteps(events: JobEvent[]): Step[] {
  const completed = events.some((e) => e.event === 'job.completed')
  const supervisorSteps = events.filter((e) => e.event === 'supervisor.step').length
  const bots = new Map<BotId, Extract<Step, { kind: 'bot' }>>()

  for (const e of events) {
    if (!e.bot_id || !e.event.startsWith('bot.')) continue
    const step = bots.get(e.bot_id) ?? { kind: 'bot' as const, bot_id: e.bot_id, status: 'running' as StepStatus }
    if (e.event === 'bot.tool_called') step.tool_id = e.tool_id
    if (e.event === 'bot.finished') step.status = 'done'
    if (e.event === 'bot.failed') step.status = 'failed'
    bots.set(e.bot_id, step)
  }

  const steps: Step[] = []
  if (supervisorSteps > 0) steps.push({ kind: 'plan', status: bots.size > 0 || supervisorSteps > 1 || completed ? 'done' : 'running' })
  steps.push(...bots.values())
  if (supervisorSteps > 1 || completed) steps.push({ kind: 'compose', status: completed ? 'done' : 'running' })
  return steps
}

// Each row is backed by an event; a new model turn confirms preceding tool calls returned.
export function buildWorkSteps(events: JobEvent[]): Step[] {
  const steps: Step[] = []
  for (const event of events) {
    if (event.event === 'supervisor.step') {
      for (const step of steps) if (step.kind !== 'bot' && step.status === 'running') step.status = 'done'
      steps.push({ kind: steps.length ? 'compose' : 'plan', status: 'running' })
    } else if (event.event === 'supervisor.tool_called' && event.tool_id) {
      steps.push({ kind: 'tool', bot_id: 'chief-accountant', tool_id: event.tool_id, status: 'running' })
    } else if (event.event === 'bot.started' && event.bot_id) {
      steps.push({ kind: 'bot', bot_id: event.bot_id, status: 'running' })
    } else if (event.event === 'bot.tool_called' && event.bot_id && event.tool_id) {
      steps.push({ kind: 'bot', bot_id: event.bot_id, tool_id: event.tool_id, status: 'running' })
    } else if (event.event === 'bot.finished' || event.event === 'bot.failed') {
      for (const step of steps) if (step.kind === 'bot' && step.bot_id === event.bot_id && step.status === 'running') step.status = event.event === 'bot.failed' ? 'failed' : 'done'
    } else if (event.event === 'job.completed') {
      for (const step of steps) if (step.kind !== 'bot') step.status = 'done'
    }
  }
  return steps
}
