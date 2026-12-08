/** 器官名称使用稳定的大写英文标识。 */
export function organLabel(name: string) {
  return name === 'focus' ? '精选记忆' : name.toUpperCase()
}
