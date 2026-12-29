import { StatisticsError } from '@/components/ui/statistics-error'
import {
  ArrowLeft,
  Download,
  MoreHorizontal,
  Network,
  Plus,
  Trash2,
  Upload,
  X,
} from 'lucide-react'
import { type ReactNode, type RefObject, useRef, useState } from 'react'

import { useQuery } from '@tanstack/react-query'

import { ChatScopeFilterPanel } from '@/components/chat-scope-filter-panel'
import { LearningCreateDialog } from '@/components/learning-create-dialog'
import { LearningSourceFilter } from '@/components/learning-source-filter'
import { Button } from '@/components/ui/button'
import {
  DataBrowserHeader,
  DataBrowserLayout,
  DataToolbar,
  MetricStrip,
} from '@/components/ui/data-browser'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import { MOBILE_GLASS_CLASS } from '@/components/layout/mobile-glass'
import { MobileHeaderActions } from '@/components/layout/MobileHeaderActions'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { type DataListView, useDataList } from '@/hooks/useDataList'
import { useToast } from '@/hooks/use-toast'
import { formatChatDisplayName, formatChatTargetLabel } from '@/lib/chat-display'
import { cn } from '@/lib/utils'
import { workbenchGlobalScope } from '@/lib/workbench-scope'

import {
  batchDeleteExpressions,
  deleteExpression,
  getChatList,
  getExpressionDetail,
  getExpressionChatTargets,
  getExpressionGroups,
  getExpressionList,
  getExpressionStats,
  setExpressionEnabled,
} from '@/lib/expression-api'

import { useExpressionImportExport } from './hooks/useExpressionImportExport'

import {
  BatchDeleteConfirmDialog,
  ClearChatExpressionsConfirmDialog,
  DeleteConfirmDialog,
  ExpressionCreateDialog,
  ExpressionEditDialog,
  LegacyExpressionImportDialog,
} from './ExpressionDialogs'
import { ExpressionClusterBrowser } from './ExpressionClusterBrowser'
import { ExpressionQualityPanel } from './ExpressionQualityPanel'
import { ExpressionList } from './ExpressionList'
import { ExpressionScopeStatus } from './ExpressionScopeStatus'

import type { ChatInfo, Expression, ExpressionGroupInfo } from '@/types/expression'

type IndicatorStatus = 'on' | 'off' | 'mixed'
type BrowseMode = 'chat' | 'group' | 'all'

/** useDataList 的筛选袋：来源范围和排序。 */
export interface ExpressionFilters {
  browseMode: BrowseMode
  selectedChatId: string
  selectedGroupIndex: number | null
  sortBy: 'time' | 'time_asc' | 'created' | 'created_asc'
}

const INITIAL_FILTERS: ExpressionFilters = {
  // 内联到 Aureus 学习页时只保留全局范围，直接显示全部表达方式。
  browseMode: workbenchGlobalScope ? 'all' : 'chat',
  selectedChatId: '',
  selectedGroupIndex: null,
  sortBy: 'time',
}


/**
 * 表达方式管理主页面
 */
export function ExpressionManagementPage({ browserHeader, retainedView }: {
  browserHeader?: ReactNode
  retainedView: RefObject<DataListView<ExpressionFilters> | undefined>
}) {
  const { toast } = useToast()
  const importInputRef = useRef<HTMLInputElement>(null)

  // 浏览面板与对话框等纯 UI 局部态
  const [browserPanelCollapsed, setBrowserPanelCollapsed] = useState(false)
  const [selectedExpression, setSelectedExpression] = useState<Expression | null>(null)
  const [isEditDialogOpen, setIsEditDialogOpen] = useState(false)
  const [isCreateDialogOpen, setIsCreateDialogOpen] = useState(false)
  const [isCreateChoiceOpen, setIsCreateChoiceOpen] = useState(false)
  const [isLegacyImportOpen, setIsLegacyImportOpen] = useState(false)
  const [deleteConfirmExpression, setDeleteConfirmExpression] = useState<Expression | null>(null)
  const [isBatchDeleteDialogOpen, setIsBatchDeleteDialogOpen] = useState(false)
  const [isClearConfirmOpen, setIsClearConfirmOpen] = useState(false)
  const [isMoreActionsOpen, setIsMoreActionsOpen] = useState(false)
  const [activeView, setActiveView] = useState<'list' | 'clusters' | 'quality'>('list')

  // 兄弟读：聊天流 / 共享组 / 统计统一以 'expression' 前缀分层，
  // list.invalidate() 失效 ['expression'] 前缀时一并刷新（读失败局部呈现，不弹全局 toast）

  const chatListQuery = useQuery({
    queryKey: ['expression', 'chats', { include_legacy: true }],
    queryFn: ({ signal }) => getChatList({ include_legacy: true }, signal),
  })
  const chatList: ChatInfo[] = chatListQuery.data ?? []
  const sourceReady = chatListQuery.isSuccess && !chatListQuery.isFetching
  const sourceAvailable = (source: string) => sourceReady && chatList.some(chat => chat.chat_id === source)

  // 列表：分页/搜索/筛选/多选统一由 useDataList 承载，保留跨页选中。
  const list = useDataList<Expression, ExpressionFilters, number>({
    domain: 'expression',
    getId: (expression) => expression.id,
    initialFilters: INITIAL_FILTERS,
    retainedView,
    preserveSelectionOnParamsChange: true,
    enabledForFilters: ({ selectedChatId }) => !workbenchGlobalScope || !selectedChatId || sourceAvailable(selectedChatId),
    placeholderScope: workbenchGlobalScope ? ({ selectedChatId }) => selectedChatId : undefined,
    queryFn: async ({ page, pageSize, search, filters, signal }) => {
      // 按共享组浏览时取该组的 chat_ids（全局组传 undefined，让后端返回全部）
      const selectedGroup =
        filters.browseMode === 'group'
          ? groups.find((group) => group.index === filters.selectedGroupIndex)
          : undefined
      // 已选中的非全局组但无任何聊天：直接返回空，避免无意义请求
      if (selectedGroup && !selectedGroup.is_global && selectedGroup.chat_ids.length === 0) {
        return { items: [], total: 0 }
      }
      const response = await getExpressionList({
        page,
        page_size: pageSize,
        search: search || undefined,
        chat_id: workbenchGlobalScope || filters.browseMode === 'chat'
          ? filters.selectedChatId || undefined : undefined,
        chat_ids: selectedGroup && !selectedGroup.is_global ? selectedGroup.chat_ids : undefined,
        include_legacy: true,
        sort_by: filters.sortBy,
      }, signal)
      return { items: response.data, total: response.total }
    },
  })

  const filters = list.filters
  const { browseMode, selectedChatId, selectedGroupIndex } = filters
  const awaitingSource = workbenchGlobalScope && !!selectedChatId && !sourceAvailable(selectedChatId)
  const showingCurrentRows = !awaitingSource && !list.isError
  if (awaitingSource && !chatListQuery.isFetching && (sourceReady || chatListQuery.isError)) {
    list.clearSelection()
    list.setFilter('selectedChatId', '')
  }

  // 统计：失败时保持占位数值，不打断页面；与列表同领域，list.invalidate() 会一并失效
  const statsQuery = useQuery({
    queryKey: ['expression', 'stats', { include_legacy: true }],
    queryFn: () => getExpressionStats({ include_legacy: true }),
  })
  const stats = statsQuery.data

  // 聊天流列表包含历史及非当前账号的数据，由条目标签区分。
  const chatTargetsQuery = useQuery({
    queryKey: ['expression', 'chat-targets'],
    queryFn: () => getExpressionChatTargets(),
    enabled: isCreateDialogOpen,
  })
  const chatNameMap = new Map<string, string>()
  chatList.forEach((chat) => chatNameMap.set(chat.chat_id, chat.chat_name))

  // 表达共享组与聊天列表保持相同的完整数据范围。
  const groupsQuery = useQuery({
    queryKey: ['expression', 'groups', { include_legacy: true }],
    queryFn: () => getExpressionGroups({ include_legacy: true }),
  })
  const groups: ExpressionGroupInfo[] = groupsQuery.data ?? []

  // 按聊天浏览时若未选中或选中项已失效，自动选第一个聊天。
  // 用「渲染期版本标记」模式（React 官方推荐）替代 effect 内 setState，避免级联渲染告警。
  const needsAutoSelectChat =
    browseMode === 'chat' &&
    chatList.length > 0 &&
    (!selectedChatId || !chatList.some((chat) => chat.chat_id === selectedChatId))
  if (needsAutoSelectChat) {
    list.setFilter('selectedChatId', chatList[0].chat_id)
  }

  // 删除末页最后一项后同步实际查询页，避免分页数字与空列表指向不同的页。
  if (!awaitingSource && !list.isPending && !list.isFetching && !list.isError && list.page > list.totalPages) {
    list.goToPage(list.totalPages)
  }

  // 写成功后清空选中再刷新，筛选后已消失的记录不能残留在批量操作里。
  const refreshAll = () => {
    list.clearSelection()
    list.invalidate()
  }

  // 当前选中的具体聊天（用于导入导出清除与作用域指示）
  const currentChat =
    browseMode === 'chat' && selectedChatId
      ? (chatList.find((chat) => chat.chat_id === selectedChatId) ?? null)
      : null

  // 导入 / 导出 / 清除：写成功后 invalidate 刷新
  const { exportSelectedExpressionsToFile, handleImportFileChange, clearCurrentChat } =
    useExpressionImportExport({
      currentChat,
      selectedIds: list.selectedIds,
      onChanged: refreshAll,
      onClearSelection: list.clearSelection,
      onCloseClearConfirm: () => setIsClearConfirmOpen(false),
    })

  const handleActiveViewChange = (view: 'list' | 'clusters' | 'quality') => {
    setActiveView(view)
    if (view === 'list') {
      list.refetch()
      statsQuery.refetch()
    }
  }

  // 聚类项只有 ID，先加载完整记录后复用编辑对话框展示与修改。
  const handleOpenExpressionById = async (expressionId: number) => {
    try {
      const result = await getExpressionDetail(expressionId)
      setSelectedExpression(result)
      setIsEditDialogOpen(true)
    } catch (error) {
      toast({
        title: '加载表达方式失败',
        description: error instanceof Error ? error.message : '无法加载表达方式',
        variant: 'destructive',
      })
    }
  }

  // 编辑表达方式
  const handleEdit = (expression: Expression) => {
    setSelectedExpression(expression)
    setIsEditDialogOpen(true)
  }

  // 删除表达方式（成功后 invalidate 刷新列表 + 统计）
  const handleDelete = async () => {
    if (!deleteConfirmExpression) return
    try {
      await deleteExpression(deleteConfirmExpression.id)
      toast({
        title: '删除成功',
        description: `已删除表达方式: ${deleteConfirmExpression.situation}`,
      })
      setDeleteConfirmExpression(null)
      refreshAll()
    } catch (error) {
      toast({
        title: '删除失败',
        description: error instanceof Error ? error.message : '无法删除表达方式',
        variant: 'destructive',
      })
    }
  }

  const handleToggleEnabled = async (expression: Expression) => {
    try {
      await setExpressionEnabled(expression.id, expression.is_enabled === false)
      toast({ title: expression.is_enabled === false ? '恢复成功' : '停用成功' })
      refreshAll()
    } catch (error) {
      toast({ title: '状态更新失败', description: error instanceof Error ? error.message : '无法更新状态', variant: 'destructive' })
    }
  }

  // 批量删除（成功后清空选中并 invalidate 刷新）
  const handleBatchDelete = async () => {
    try {
      await batchDeleteExpressions(Array.from(list.selectedIds))
      toast({
        title: '批量删除成功',
        description: `已删除 ${list.selectedCount} 个表达方式`,
      })
      list.clearSelection()
      setIsBatchDeleteDialogOpen(false)
      refreshAll()
    } catch (error) {
      toast({
        title: '批量删除失败',
        description: error instanceof Error ? error.message : '无法批量删除表达方式',
        variant: 'destructive',
      })
    }
  }

  // 浏览维度切换：按聊天 / 按共享组 / 全部（变更后 setFilter 自动重置页码并清空选中）
  const handleBrowseModeChange = (mode: BrowseMode) => {
    list.setFilter('browseMode', mode)
    if (mode === 'chat' && !selectedChatId && chatList.length > 0) {
      list.setFilter('selectedChatId', chatList[0].chat_id)
    }
    if (mode !== 'chat') {
      list.setFilter('selectedChatId', '')
    }
    if (mode === 'group' && selectedGroupIndex === null && groups.length > 0) {
      list.setFilter('selectedGroupIndex', groups[0].index)
    }
    if (mode !== 'group') {
      list.setFilter('selectedGroupIndex', null)
    }
  }

  const handleChatChange = (chatId: string) => {
    list.setFilter('selectedChatId', chatId)
  }

  const handleGroupChange = (groupIndex: number | null) => {
    list.setFilter('selectedGroupIndex', groupIndex)
  }

  const summarizeStatus = (values: boolean[]): IndicatorStatus => {
    if (values.every(Boolean)) {
      return 'on'
    }
    if (values.every((value) => !value)) {
      return 'off'
    }
    return 'mixed'
  }

  return (
    <div className="flex h-full min-h-0 min-w-0 flex-col overflow-hidden p-3 pb-4 sm:p-4">
      {activeView !== 'list' && (
        <div className="mb-4 flex shrink-0 justify-end gap-2 sm:mb-3">
          {/* 手机上由页头的「列表模式」返回，这里不再重复 */}
          <Button
            variant="outline"
            onClick={() => handleActiveViewChange('list')}
            className="h-10 justify-center gap-2 max-lg:hidden sm:h-9"
          >
            <ArrowLeft className="h-4 w-4" />
            返回表达
          </Button>
        </div>
      )}

      <div
        className={
          activeView === 'list'
            ? 'flex min-h-0 flex-1 flex-col gap-4 overflow-y-auto lg:overflow-hidden'
            : 'hidden'
        }
      >
        <DataBrowserHeader
          navigation={browserHeader}
          summary={
            <>
              <MetricStrip
                items={[
                  { label: '总数量', value: stats?.total.toLocaleString() ?? '—' },
                  {
                    label: '近7天新增',
                    value: stats ? `+${stats.recent_7days.toLocaleString()}` : '—',
                    positive: true,
                  },
                  { label: '已停用', value: stats ? (stats.disabled_count ?? 0).toLocaleString() : '—' },
                ]}
              />
            </>
          }
        />
        <StatisticsError error={statsQuery.error} pending={statsQuery.isFetching}
          onRetry={() => { void statsQuery.refetch() }} />
        <DataBrowserLayout
          data-layout={workbenchGlobalScope ? 'single' : undefined}
          sidebar={
            workbenchGlobalScope ? null : <ChatScopeFilterPanel
              density="compact"
              title="聊天范围"
              titleMeta={
                browseMode === 'chat'
                  ? `${chatList.length} 个`
                  : browseMode === 'group'
                    ? `${groups.length} 组`
                    : undefined
              }
              modes={[
                { label: '聊天', value: 'chat' },
                { label: '组', value: 'group' },
                { label: '全部', value: 'all' },
              ]}
              activeMode={browseMode}
              onModeChange={handleBrowseModeChange}
              items={
                browseMode === 'chat'
                  ? chatList.map((chat) => ({
                      id: chat.chat_id,
                      label: (
                        <span className="flex min-w-0 items-center gap-1">
                          <span className="truncate">{chat.chat_name}</span>
                          {(chat.is_legacy || chat.is_other_account) && (
                            <span className="shrink-0 rounded border px-1 text-[10px] font-normal">
                              {chat.is_legacy ? '旧格式' : '其他账号'}
                            </span>
                          )}
                        </span>
                      ),
                      description: formatChatTargetLabel(chat),
                      descriptionTitle: formatChatTargetLabel(chat),
                      meta: chat.expression_count?.toLocaleString(),
                      title: formatChatDisplayName(chat.chat_name, chat.account_id),
                      trailing: (
                        <ExpressionScopeStatus
                          enableLearning={chat.enable_learning ? 'on' : 'off'}
                          useExpression={chat.use_expression ? 'on' : 'off'}
                        />
                      ),
                    }))
                  : browseMode === 'group'
                    ? groups.map((group) => {
                        const memberNames = group.members
                          .map((member) =>
                            formatChatDisplayName(member.chat_name, member.account_id)
                          )
                          .join('、')
                        return {
                          id: group.index,
                          label: `${group.name}${group.is_global ? '（全局）' : ''}`,
                          description: memberNames || '暂无已解析聊天',
                          descriptionTitle: memberNames,
                          title: memberNames,
                          trailing: group.members.length > 0 ? (
                            <ExpressionScopeStatus
                              enableLearning={summarizeStatus(
                                group.members.map((member) => member.enable_learning)
                              )}
                              useExpression={summarizeStatus(
                                group.members.map((member) => member.use_expression)
                              )}
                            />
                          ) : undefined,
                        }
                      })
                    : []
              }
              selectedItemId={browseMode === 'chat' ? selectedChatId : selectedGroupIndex}
              onItemSelect={(id) => {
                if (browseMode === 'chat') handleChatChange(String(id))
                else if (browseMode === 'group') handleGroupChange(Number(id))
              }}
              emptyContent={
                <div className="text-muted-foreground px-2 py-6 text-center text-sm">
                  {browseMode === 'group' ? '暂无共享组' : '当前显示全部表达方式'}
                </div>
              }
              collapsed={browserPanelCollapsed}
              onCollapsedChange={setBrowserPanelCollapsed}
              collapseLabel="折叠浏览列表"
              expandLabel="展开浏览列表"
              listClassName="max-h-64 lg:max-h-none"
            />
          }
        >
          <ExpressionList
            className="min-h-0"
            toolbar={
              <DataToolbar
                search={list.searchInput}
                onSearchChange={list.setSearchInput}
                placeholder="搜索情境、风格或上下文..."
                actions={
                  <>
                    {workbenchGlobalScope && <LearningSourceFilter
                      label="表达来源"
                      selected={selectedChatId}
                      sources={chatList.map(chat => ({ ...chat, id: chat.chat_id }))}
                      loading={chatListQuery.isPending || chatListQuery.isFetching}
                      failed={chatListQuery.isError}
                      onChange={(source) => { list.clearSelection(); handleChatChange(source) }}
                    />}
                    <Select
                      value={filters.sortBy}
                      onValueChange={(value: ExpressionFilters['sortBy']) => list.setFilter('sortBy', value)}
                    >
                      <SelectTrigger className="h-8 w-[130px]" aria-label="表达方式排序">
                        <SelectValue />
                      </SelectTrigger>
                      <SelectContent>
                        <SelectItem value="time">最近活跃</SelectItem>
                        <SelectItem value="time_asc">最早活跃</SelectItem>
                        <SelectItem value="created">最新创建</SelectItem>
                        <SelectItem value="created_asc">最早创建</SelectItem>
                      </SelectContent>
                    </Select>
                    <Button
                      variant="outline"
                      size="icon-sm"
                      onClick={exportSelectedExpressionsToFile}
                      disabled={(!currentChat && !workbenchGlobalScope) || list.selectedCount === 0}
                      title="导出所选"
                      aria-label="导出所选"
                    >
                      <Download className="h-4 w-4" />
                    </Button>
                    <DropdownMenu open={isMoreActionsOpen} onOpenChange={setIsMoreActionsOpen}>
                      <DropdownMenuTrigger asChild>
                        <Button
                          variant="outline"
                          size="icon-sm"
                          className="data-[state=open]:bg-accent shrink-0"
                          title="更多"
                          aria-label={isMoreActionsOpen ? '关闭更多操作' : '更多操作'}
                        >
                          <span className="relative h-3.5 w-3.5" aria-hidden="true">
                            <MoreHorizontal
                              className={`absolute inset-0 h-3.5 w-3.5 transition-all duration-200 ease-out ${
                                isMoreActionsOpen
                                  ? 'scale-0 rotate-90 opacity-0'
                                  : 'scale-100 rotate-0 opacity-100'
                              }`}
                            />
                            <X
                              className={`absolute inset-0 h-3.5 w-3.5 transition-all duration-200 ease-out ${
                                isMoreActionsOpen
                                  ? 'scale-100 rotate-0 opacity-100'
                                  : 'scale-0 -rotate-90 opacity-0'
                              }`}
                            />
                          </span>
                        </Button>
                      </DropdownMenuTrigger>
                      <DropdownMenuContent align="end" className="expression-actions-menu-content">
                        <DropdownMenuItem onSelect={() => handleActiveViewChange('clusters')}>
                          <Network className="mr-2 h-4 w-4" />
                          聚类
                        </DropdownMenuItem>
                        <DropdownMenuItem onSelect={() => handleActiveViewChange('quality')}>
                          表达质检记录
                        </DropdownMenuItem>
                        <DropdownMenuItem onSelect={() => setIsLegacyImportOpen(true)}>
                          <Upload className="mr-2 h-4 w-4" />
                          从旧版本导入
                        </DropdownMenuItem>
                        <DropdownMenuItem
                          disabled={!currentChat && !workbenchGlobalScope}
                          onSelect={() => importInputRef.current?.click()}
                        >
                          <Upload className="mr-2 h-4 w-4" />
                          导入
                        </DropdownMenuItem>
                        <DropdownMenuItem
                          className="text-destructive focus:text-destructive"
                          disabled={!currentChat}
                          onSelect={() => setIsClearConfirmOpen(true)}
                        >
                          <Trash2 className="mr-2 h-4 w-4" />
                          清除
                        </DropdownMenuItem>
                      </DropdownMenuContent>
                    </DropdownMenu>
                    <Button size="sm" onClick={() => setIsCreateChoiceOpen(true)} aria-label="新增表达">
                      <Plus className="h-4 w-4" />
                      新增
                    </Button>
                    <input
                      ref={importInputRef}
                      type="file"
                      accept="application/json,.json"
                      className="hidden"
                      onChange={handleImportFileChange}
                    />
                  </>
                }
              >
                {/* 多选后的操作留在窗口工具栏里，不挤出第二个外框。 */}
                {list.selectedCount > 0 && showingCurrentRows && !list.isPlaceholderData && (
                  <div className="mt-3 flex flex-wrap items-center gap-2 border-t pt-3">
                    <span className="text-muted-foreground mr-auto text-xs">
                      已选择 {list.selectedCount} 个表达方式
                    </span>
                    <Button variant="outline" size="xs" onClick={list.clearSelection}>
                      取消选择
                    </Button>
                    <Button
                      variant="destructive"
                      size="xs"
                      onClick={() => setIsBatchDeleteDialogOpen(true)}
                    >
                      <Trash2 className="h-3 w-3" />
                      批量删除
                    </Button>
                  </div>
                )}
              </DataToolbar>
            }
            expressions={showingCurrentRows ? list.items : []}
            loading={list.isPending || awaitingSource}
            total={list.total}
            page={list.page}
            pageSize={list.pageSize}
            selectedIds={list.selectedIds}
            chatNameMap={chatNameMap}
            hideChatColumn={
              (browseMode === 'chat' && selectedChatId !== '') ||
              (browseMode === 'group' && selectedGroupIndex !== null)
            }
            onEdit={handleEdit}
            onDelete={(expression) => setDeleteConfirmExpression(expression)}
            onToggleEnabled={handleToggleEnabled}
            onToggleSelect={list.toggle}
            onToggleSelectAll={list.toggleAll}
            onPageChange={list.goToPage}
            onPrefetchPage={list.prefetchPage}
            onPageSizeChange={list.setPageSize}
          />
        </DataBrowserLayout>
      </div>

      {activeView !== 'list' && <MobileHeaderActions>
        <button
          type="button"
          onClick={() => handleActiveViewChange('list')}
          data-mobile-header-text-button="true"
          className={cn('h-11 rounded-full px-4 text-[15px]', MOBILE_GLASS_CLASS)}
        >
          返回表达
        </button>
      </MobileHeaderActions>}

      {activeView === 'clusters' && (
        <ExpressionClusterBrowser onOpenExpression={handleOpenExpressionById} />
      )}
      {activeView === 'quality' && <ExpressionQualityPanel />}

      {/* 创建对话框 */}
      <LearningCreateDialog
        open={isCreateChoiceOpen}
        onOpenChange={setIsCreateChoiceOpen}
        kind="expression"
        initialTargetIds={currentChat ? [currentChat.chat_id] : []}
        onManual={() => setIsCreateDialogOpen(true)}
        onSuccess={(isGlobal) => {
          if (isGlobal) handleBrowseModeChange('all')
          refreshAll()
        }}
      />
      <ExpressionCreateDialog
        open={isCreateDialogOpen}
        onOpenChange={setIsCreateDialogOpen}
        chatList={chatTargetsQuery.data ?? []}
        onSuccess={(isGlobal) => {
          if (isGlobal) handleBrowseModeChange('all')
          refreshAll()
          setIsCreateDialogOpen(false)
        }}
      />

      {/* 编辑对话框 */}
      <ExpressionEditDialog
        expression={selectedExpression}
        open={isEditDialogOpen}
        onOpenChange={setIsEditDialogOpen}
        chatList={chatList}
        onSuccess={() => {
          refreshAll()
          setIsEditDialogOpen(false)
        }}
      />

      <LegacyExpressionImportDialog
        open={isLegacyImportOpen}
        onOpenChange={setIsLegacyImportOpen}
        chatList={chatList}
        onSuccess={refreshAll}
      />

      {/* 删除确认对话框 */}
      <DeleteConfirmDialog
        expression={deleteConfirmExpression}
        open={!!deleteConfirmExpression}
        onOpenChange={() => setDeleteConfirmExpression(null)}
        onConfirm={handleDelete}
      />

      {/* 批量删除确认对话框 */}
      <BatchDeleteConfirmDialog
        open={isBatchDeleteDialogOpen}
        onOpenChange={setIsBatchDeleteDialogOpen}
        onConfirm={handleBatchDelete}
        count={list.selectedCount}
      />

      <ClearChatExpressionsConfirmDialog
        open={isClearConfirmOpen}
        onOpenChange={setIsClearConfirmOpen}
        chatName={currentChat?.chat_name || ''}
        onConfirm={clearCurrentChat}
      />
    </div>
  )
}
