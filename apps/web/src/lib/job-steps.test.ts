import { describe, expect, it } from 'vitest'
import { jobScript } from '../api/mock-data'
import { buildSteps } from './job-steps'

const script = jobScript(['procurement', 'tax'], 0)
const until = (ms: number) => script.filter((e) => Date.parse(e.at) <= ms)

describe('buildSteps', () => {
  it('starts with planning only', () => {
    expect(buildSteps(until(0))).toEqual([{ kind: 'plan', status: 'running' }])
  })

  it('shows bots running with the tool they called', () => {
    const steps = buildSteps(until(800))
    expect(steps[0]).toEqual({ kind: 'plan', status: 'done' })
    expect(steps[1]).toEqual({ kind: 'bot', bot_id: 'procurement', tool_id: 'price_check', status: 'running' })
  })

  it('ends with every step done after job.completed', () => {
    const steps = buildSteps(script)
    expect(steps.map((s) => s.kind)).toEqual(['plan', 'bot', 'bot', 'compose'])
    expect(steps.every((s) => s.status === 'done')).toBe(true)
  })

  it('marks a failed bot', () => {
    const steps = buildSteps([
      { event: 'supervisor.step', at: '1' },
      { event: 'bot.started', bot_id: 'tax', at: '2' },
      { event: 'bot.failed', bot_id: 'tax', at: '3' },
    ])
    expect(steps[1]).toMatchObject({ bot_id: 'tax', status: 'failed' })
  })
})
