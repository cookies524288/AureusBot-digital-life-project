import { useMutation, useQuery } from '@tanstack/react-query'
import { useState } from 'react'

import { exportLanguage, importCorpus, previewCorpus, type LanguagePreview } from '../../memory/corpus-data'
import {
  createExpression, editExpression, expressionKey, getExpression, getGrant, getTargets, importLegacy,
  importSelected, previewLegacy, saveGrant, type Expression,
} from './expression-api'
import { downloadExpression, legacyDefaults, legacyMappings, parseSelectedPackage, useExpressionRefresh, validateExpression } from './expression-data'

import { useExpressionRequest } from './expression-request'

export function useExpressionDetail(id: number) {
  return useQuery({ queryKey: [...expressionKey, 'detail', id], queryFn: ({ signal }) => getExpression(id, signal) })
}

function useTargets(enabled = true) {
  return useQuery({ queryKey: [...expressionKey, 'targets'], queryFn: ({ signal }) => getTargets(signal), enabled })
}

export function useExpressionEditor(entry: Expression | undefined, initialChat: string, close: () => void) {
  const [situation, setSituation] = useState(entry?.situation ?? '')
  const [style, setStyle] = useState(entry?.style ?? '')
  const [scope, setScope] = useState(initialChat)
  const targets = useTargets(!entry)
  const refresh = useExpressionRefresh()
  const save = useMutation({
    mutationFn: () => {
      const body = validateExpression(situation, style)
      return entry ? editExpression(entry.id, body) : createExpression(body, scope)
    },
    onSuccess: () => { close(); return refresh() },
  })
  return { situation, setSituation, style, setStyle, scope, setScope, targets, save }
}

export function useLegacyImport() {
  const [mode, setMode] = useState<'file' | 'path'>('file')
  const [file, setFile] = useState<File>()
  const [path, setPath] = useState('')
  const [mapping, setMapping] = useState<Record<string, string>>({})
  const targets = useTargets()
  const refresh = useExpressionRefresh()
  const preview = useMutation({ mutationFn: previewLegacy, onSuccess: result => setMapping(legacyDefaults(result.groups)) })
  const mappings = preview.data ? legacyMappings(preview.data.groups, mapping) : []
  const write = useMutation({
    mutationFn: () => {
      if (!preview.data || !mappings.length) throw new Error('至少要映射一个当前会话。')
      return importLegacy(preview.data.db_path, mappings)
    },
    onSuccess: () => { preview.reset(); return refresh() },
  })
  const reset = () => { preview.reset(); write.reset() }
  return { mode, setMode, file, setFile, path, setPath, mapping, setMapping, mappings, targets, preview, write, reset }
}

export function usePackageImport() {
  const request = useExpressionRequest()
  const [file, setFile] = useState<File>()
  const refresh = useExpressionRefresh()
  const preview = useMutation({ mutationFn: async (source: File) => {
    const report = await request(signal => previewCorpus('expression', source, false, signal))
    if (!('can_save' in report)) throw new Error('服务未返回表达包预览。')
    return { file: source, report }
  } })
  const write = useMutation({
    mutationFn: async ({ file, report }: { file: File; report: LanguagePreview }) => {
      const receipt = await request(signal => importCorpus('expression', file, false, report.digest, signal))
      if (!('can_recall' in receipt)) throw new Error('服务未返回表达包导入回执。')
      return receipt
    },
    onSuccess: () => { preview.reset(); return refresh() },
  })
  const download = useMutation({ mutationFn: () => request(signal => exportLanguage('expression', signal)),
    onSuccess: blob => downloadExpression(blob, 'aureus-expression.json'),
  })
  const choose = (next: File | undefined) => { setFile(next); preview.reset(); write.reset() }
  return { file, choose, preview, write, download }
}

export function useSelectedImport(chatId: string | undefined) {
  const [file, setFile] = useState<File>()
  const refresh = useExpressionRefresh()
  const write = useMutation({ mutationFn: async (source: File) => importSelected(parseSelectedPackage(await source.text()), chatId), onSuccess: refresh })
  return { file, setFile, write }
}

export function useClusterGrant(entry: Expression) {
  const [password, setPassword] = useState('')
  const refresh = useExpressionRefresh()
  const grant = useQuery({ queryKey: [...expressionKey, 'grant', entry.entry_key],
    queryFn: ({ signal }) => getGrant(entry.entry_key, signal), staleTime: 0,
  })
  const save = useMutation({
    mutationFn: (version: string | null) => saveGrant(entry.entry_key, version, password),
    onSettled: () => setPassword(''),
    onSuccess: refresh,
  })
  return { password, setPassword, grant, save }
}
