import { useEffect, useRef, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { importCorpus, inspectIntegrity, previewCorpus, type MaterialReport } from '../../memory/corpus-data'
import { confirmReplacement, exportEmojiPackage, maintainThumbnails, replacementChoices, suggestReplacement, thumbnailStats,
  type CacheAction, type Emoji, type Replacement } from './emoji-api'
import { emojiKey, normalizeTags, refreshEmojis, submitUploads, uploadProblem, type UploadRow } from './emoji-data'

export function useEmojiUpload() {
  const client = useQueryClient()
  const [rows, setRows] = useState<UploadRow[]>([])
  const [mode, setMode] = useState<'individual' | 'shared'>('individual')
  const [sharedTags, setSharedTags] = useState('')
  const [register, setRegister] = useState(false)
  const upload = useMutation({
    mutationFn: () => submitUploads(rows, mode, sharedTags, register),
    onSuccess: result => {
      if (result.uploaded) void refreshEmojis(client)
    },
  })
  const problem = rows.length ? uploadProblem(rows.map(row => row.file)) : null
  return {
    rows, mode, setMode, sharedTags, setSharedTags, register, setRegister, upload, problem,
    ready: rows.length > 0 && !problem && (mode === 'shared' || rows.every(row => normalizeTags(row.tags))),
    choose: (files: File[]) => {
      upload.reset()
      if (files.length < 2) setMode('individual')
      setRows(files.map(file => ({ file, tags: '' })))
    },
    setTags: (index: number, tags: string) => setRows(previous => previous.map((row, i) => i === index ? { ...row, tags } : row)),
  }
}

export function useReplacement(emoji: Emoji) {
  const client = useQueryClient()
  const [offset, setOffset] = useState(0)
  const [choice, setChoice] = useState<Replacement>()
  const [receipt, setReceipt] = useState(false)
  const options = useQuery({
    queryKey: [...emojiKey, 'replacement', emoji.emoji_hash, offset],
    queryFn: ({ signal }) => replacementChoices(emoji.emoji_hash, offset, signal), enabled: !receipt,
  })
  const suggest = useMutation({ mutationFn: () => suggestReplacement(emoji.emoji_hash), onSuccess: result => setChoice(result.item ?? undefined) })
  const confirm = useMutation({ mutationFn: (selected: Replacement) => confirmReplacement(selected), onSuccess: () => {
    setReceipt(true)
    void refreshEmojis(client)
  } })
  return {
    options, offset, choice, suggest, confirm, receipt,
    setOffset: (next: number) => { setChoice(undefined); confirm.reset(); setOffset(next) },
    select: (next: Replacement | undefined) => { confirm.reset(); setChoice(next) },
    refresh: () => { setChoice(undefined); confirm.reset(); void options.refetch() },
  }
}

export function useCacheMaintenance() {
  const client = useQueryClient()
  const [limit, setLimit] = useState('100')
  const [confirmClear, setConfirmClear] = useState(false)
  const stats = useQuery({ queryKey: [...emojiKey, 'thumbnail-cache'], queryFn: ({ signal }) => thumbnailStats(signal) })
  const action = useMutation({
    mutationFn: (kind: CacheAction) => maintainThumbnails(kind, Number(limit)),
    onSuccess: () => {
      void stats.refetch()
      void client.invalidateQueries({ queryKey: ['learning-emoji-image'], predicate: query => query.state.status === 'error' })
    },
    onSettled: () => setConfirmClear(false),
  })
  const validLimit = /^\d+$/.test(limit) && Number(limit) >= 1 && Number(limit) <= 1000
  return { stats, limit, setLimit, validLimit, confirmClear, setConfirmClear, action }
}

function useRequestSignal() {
  const controller = useRef<AbortController | null>(null)
  useEffect(() => () => controller.current?.abort(), [])
  return () => {
    controller.current = new AbortController()
    return controller.current.signal
  }
}

export function useIntegrityPreview() {
  const signal = useRequestSignal()
  return useMutation({ mutationFn: () => inspectIntegrity(signal()) })
}

export function useImportEmojiPackage() {
  const client = useQueryClient()
  const signal = useRequestSignal()
  const [file, setFile] = useState<File>()
  const [register, setRegister] = useState(false)
  const preview = useMutation({ mutationFn: async (target: File) => {
    const result = await previewCorpus('emoji', target, register, signal())
    if (!('members' in result)) throw new Error('服务未返回有效的表情素材集预检。')
    return result
  } })
  const install = useMutation({ mutationFn: async ({ target, digest }: { target: File; digest: string }) => {
    return await importCorpus('emoji', target, register, digest, signal()) as MaterialReport
  }, onSuccess: () => { void refreshEmojis(client) } })
  function reset() { preview.reset(); install.reset() }
  return {
    file, register, preview, install, pending: preview.isPending || install.isPending,
    setFile: (value: File | undefined) => { reset(); setFile(value) },
    setRegister: (value: boolean) => { reset(); setRegister(value) },
  }
}

const exportLimit = 20
const licenseLimit = 500

export function useExportEmojiPackage(keys: string[]) {
  const [license, setLicense] = useState('')
  const assets = keys.filter(key => key.startsWith('asset:'))
  const error = assets.length !== keys.length ? '所选记录包含缺少原件的表情包。'
    : !assets.length || assets.length > exportLimit ? `请选择 1 到 ${exportLimit} 个表情包。` : null
  const download = useMutation({
    mutationFn: () => exportEmojiPackage(assets, license.trim()),
    onSuccess: blob => {
      const href = URL.createObjectURL(blob)
      const link = document.createElement('a')
      link.href = href
      link.download = 'aureus-emoji-materials.json'
      link.click()
      window.setTimeout(() => URL.revokeObjectURL(href), 1000)
    },
  })
  return { license, licenseLimit, setLicense, error, ready: !error && !!license.trim(), download }
}
