import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef, useState } from 'react'

import { learningResourceKeys } from '../../../lib/query'
import { learningError } from '../api'
import { extractTextCandidates, importLearningCandidates, mergeCandidates, prepareLearningText, readLearningTargets,
  type LearnedCandidate, type LearningKind } from './text-learning-data'

type Chunk = { status: 'pending' | 'succeeded' } | { status: 'failed'; error: string }
const emptyTask = { chunks: [] as string[], states: [] as Chunk[], candidates: [] as LearnedCandidate[] }

export function useTextLearning(kind: LearningKind) {
  const client = useQueryClient()
  const [text, setText] = useState('')
  const [task, setTask] = useState(emptyTask)
  const [current, setCurrent] = useState<number>()
  const [paused, setPaused] = useState(false)
  const [error, setError] = useState('')
  const [selected, setSelected] = useState<Set<number>>(new Set())
  const [edits, setEdits] = useState<Record<number, LearnedCandidate>>({})
  const [imported, setImported] = useState<Record<string, Set<number>>>({})
  const [result, setResult] = useState('')
  const [global, setGlobal] = useState(false)
  const [targetIds, setTargetIds] = useState<string[]>([])
  const request = useRef<AbortController>(null)
  const stop = useRef(false)
  useEffect(() => () => request.current?.abort(), [])
  const targets = useQuery({ queryKey: [...learningResourceKeys[kind], 'text-targets'],
    queryFn: ({ signal }) => readLearningTargets(kind, signal), enabled: task.candidates.length > 0 })
  const validTargetIds = targetIds.filter(id => targets.data?.some(target => target.id === id))
  const targetKey = global ? 'global' : JSON.stringify([...validTargetIds].sort())
  const importedIndices = imported[targetKey]
  const available = task.candidates.flatMap((_, index) => importedIndices?.has(index) ? [] : [index])
  const selectedIndices = available.filter(index => selected.has(index))
  const edited = task.candidates.map((candidate, index) => edits[index] ?? candidate)
  const readyToImport = (global || validTargetIds.length > 0) && selectedIndices.length > 0
    && selectedIndices.every(index => edited[index].title.trim() && edited[index].description.trim())

  const preview = useMutation({
    mutationFn: async () => {
      const controller = new AbortController()
      request.current = controller
      try {
        const { chunks } = await prepareLearningText(text, controller.signal)
        if (!controller.signal.aborted) setTask({ chunks, states: chunks.map(() => ({ status: 'pending' })), candidates: [] })
      } finally { request.current = null }
    },
    onError: cause => setError(learningError(cause)),
  })
  const learning = useMutation({ mutationFn: async (retry?: number[]) => {
    const controller = new AbortController()
    request.current = controller
    try {
      const parts = task.chunks
      const states: Chunk[] = [...task.states]
      let candidates = task.candidates
      setTask({ chunks: parts, states: [...states], candidates })
      const queue = retry ?? states.flatMap((chunk, index) => chunk.status === 'pending' ? [index] : [])
      for (const index of queue) {
        if (stop.current || controller.signal.aborted) break
        setCurrent(index)
        try {
          const extracted = await extractTextCandidates(kind, parts[index], controller.signal)
          if (controller.signal.aborted) return
          const next = mergeCandidates(candidates, extracted.candidates, kind)
          const newIndices = next.slice(candidates.length).map((_, offset) => candidates.length + offset)
          setSelected(previous => new Set([...previous, ...newIndices]))
          candidates = next
          states[index] = { status: 'succeeded' }
        } catch (cause) {
          if (controller.signal.aborted) return
          states[index] = { status: 'failed', error: learningError(cause) }
        }
        setTask({ chunks: parts, states: [...states], candidates })
      }
    } catch (cause) {
      if (!controller.signal.aborted) setError(learningError(cause))
    } finally {
      request.current = null
      setCurrent(undefined)
      setPaused(false)
    }
  } })
  const importing = useMutation({
    mutationFn: async ({ key, indices, candidates, ids, shared }: {
      key: string; indices: number[]; candidates: LearnedCandidate[]; ids: string[]; shared: boolean
    }) => {
      const receipt = await importLearningCandidates(kind, ids, shared, candidates)
      if (!receipt.success) throw new Error(receipt.message)
      return { key, indices, receipt }
    },
    onSuccess: ({ key, indices, receipt }) => {
      void client.invalidateQueries({ queryKey: learningResourceKeys[kind] })
      const message = `成功导入 ${receipt.imported_count} 条，跳过重复 ${receipt.skipped_count} 条，失败 ${receipt.failed_count} 条。`
      if (receipt.failed_count) { setError(message); return }
      setResult(message)
      setImported(previous => ({ ...previous, [key]: new Set([...(previous[key] ?? []), ...indices]) }))
      setSelected(previous => new Set([...previous].filter(index => !indices.includes(index))))
    },
    onError: cause => setError(learningError(cause)),
  })
  const failed = task.states.flatMap((chunk, index) => chunk.status === 'failed' ? [index] : [])
  const succeeded = task.states.filter(chunk => chunk.status === 'succeeded').length
  return {
    kind, text, setText, task, failed, succeeded, current, paused, error, selected, available, selectedIndices,
    edited, importedIndices, targets, global, setGlobal, targetIds: validTargetIds, setTargetIds, result, readyToImport,
    preparing: preview.isPending,
    preview() { if (!request.current && !preview.isPending) { setError(''); preview.mutate() } },
    running: learning.isPending, importing: importing.isPending,
    learn(retry?: number[]) {
      if (request.current || learning.isPending || !task.chunks.length) return
      stop.current = false
      setError('')
      learning.mutate(retry)
    },
    pause() { stop.current = true; setPaused(true) },
    reset() {
      setTask(emptyTask); setSelected(new Set()); setEdits({}); setImported({}); setError(''); setResult('')
    },
    selectAll(enabled: boolean) { setSelected(new Set(enabled ? available : [])) },
    select(index: number, enabled: boolean) {
      setSelected(previous => {
        const next = new Set(previous)
        if (enabled) next.add(index)
        else next.delete(index)
        return next
      })
    },
    edit(index: number, patch: Partial<LearnedCandidate>) {
      setEdits(previous => ({ ...previous, [index]: { ...(previous[index] ?? task.candidates[index]), ...patch } }))
    },
    importSelected() {
      if (!readyToImport || importing.isPending) return
      setResult('')
      setError('')
      importing.mutate({ key: targetKey, indices: selectedIndices, candidates: selectedIndices.map(index => edited[index]),
        shared: global, ids: global ? [] : validTargetIds })
    },
  }
}

export type TextLearning = ReturnType<typeof useTextLearning>
