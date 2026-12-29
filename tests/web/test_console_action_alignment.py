"""Measure the alignment of shared icon actions against their owning rows."""

from pathlib import Path

import pytest

from tests.web.test_console_browser import _console_browser, _console_service, _evaluate, _navigate
from tests.web.test_console_dialog_motion import _FIXTURE, _MOUNT
from tests.web.test_console_model_editor_appearance import source_console

pytestmark = pytest.mark.browser


@pytest.mark.parametrize("width", [375, 1280])
def test_action_groups_stay_with_their_controls(tmp_path: Path, width: int) -> None:
    with (
        _console_service(tmp_path, ready_password=True) as service,
        source_console(service.origin, tmp_path / "source") as origin,
        _console_browser(tmp_path / "chrome", origin, width, 844) as browser,
    ):
        _navigate(browser, "/auth")
        _evaluate(browser, _MOUNT)
        _evaluate(
            browser,
            _FIXTURE
            + """
const {IconButton} = await import('/src/ui/Button.tsx');
const {Inline} = await import('/src/ui/Inline.tsx');
const {Pager} = await import('/src/ui/Pager.tsx');
const {ButtonLabel} = await import('/src/ui/Feedback.tsx');
const {DataTable} = await import('/src/ui/DataTable.tsx');
const {SettingRow} = await import('/src/ui/Editing.tsx');
const {Input} = await import('/src/ui/Input.tsx');
const {AssetWorkspace} = await import('/src/ui/AssetGrid.tsx');
const {CardHeading} = await import('/src/ui/Composites.tsx');
const {PageHeader} = await import('/src/ui/PageHeader.tsx');
const {SourceLicenseDialog} = await import('/src/SourceLicenseDialog.tsx');
const action = icon => h(IconButton, {icon, key:icon, label:icon});
const near = (x, y, label) => check(Math.abs(x-y) < 1, label + ': ' + x + ', ' + y);
const rect = element => element.getBoundingClientRect();
const right = (row, item) => {
  const css = getComputedStyle(row);
  near(rect(item).right, rect(row).left + row.clientWidth - parseFloat(css.paddingRight),
    row.className + ' end');
};
const group = (row, end = true) => {
  const parts = [...row.children].filter(child =>
    child.matches('button:not([hidden]), a[download], input, .ui-receipt-slot'));
  check(parts.length >= 2, row.className + ' actions');
  const gap = parseFloat(getComputedStyle(row).columnGap);
  for (const [index, item] of parts.entries()) {
    const box = rect(item);
    if (item.matches('.ui-btn-icon')) near(box.width, box.height, item.ariaLabel);
    if (!index) continue;
    const prev = rect(parts[index - 1]);
    near(box.top + box.height/2, prev.top + prev.height/2, row.className + ' center');
    if (end) near(box.left - prev.right, gap, row.className + ' gap');
  }
  if (end) right(row, parts.at(-1));
};
await document.fonts.ready;
const login = document.querySelector('.ui-task-form');
right(login, login.querySelector('button[type=submit]'));
render(h('div', {},
  h(PageHeader, {title:'示例', actions:[action('refresh'), action('plus')]}),
  h(AssetWorkspace, {summary:'10 项', batch:[action('selectAll'), action('batch'),
    h(ButtonLabel, {key:'count', reserve:['100/100']}, '100/100')]}),
  h(CardHeading, {title:'记录', actions:[action('edit'), action('trash')]}),
  h(SettingRow, {label:'字体', reset:action('reset'), feedback:action('undo')}, h(Input)),
  h(DataTable, {label:'示例', rows:[1], rowKey:id=>id, columns:[
    {kind:'name', label:'名称', cell:()=> '示例'},
    {kind:'actions', label:'操作', cell:()=> h(Inline, {justify:'end', wrap:false},
      action('edit'), action('trash'))},
  ]}),
  h(Pager, {page:3, totalPages:12, jumpLabel:'跳页', onPageChange(){}})));
await frame();
const groups = ['.ui-asset-batch', '.ui-card-heading', 'td[data-kind=actions] > .ui-inline'];
for (const selector of groups) group(host.querySelector(selector));
const pageHeader = host.querySelector('.ui-page-header');
group(pageHeader.lastElementChild);
right(pageHeader, pageHeader.lastElementChild);
const count = host.querySelector('.ui-asset-batch .ui-receipt-slot');
const range = document.createRange();
range.selectNodeContents(count.lastElementChild);
near(rect(count).width, rect(range).width, 'no stretched count');
const field = host.querySelector('.ui-setting-control');
const [reset, undo] = field.querySelectorAll('button');
right(field, reset);
right(field, undo);
const pager = host.querySelector('.ui-pager');
group(pager, false);
near(rect(pager.firstElementChild).left - rect(pager).left,
  rect(pager).right - rect(pager.lastElementChild).right, 'center paging');
render(h(Dialog, {open:true, title:'核对', onOpenChange(){},
  headerAction:[action('undo'), action('close')], actions:[action('close'), action('check')]},
  '请确认'));
await settled(modal());
group(modal().querySelector('.ui-dialog-head'));
group(modal().querySelector('.ui-dialog-actions'));
render(null);
check(focused(), 'closed dialog restored trigger focus');
let confirmations = 0;
let cancellations = 0;
const prompt = pending => render(h(ConfirmDialog, {
  open:true, title:'删除合成条目', message:'该操作无法撤销。', pending, danger:true,
  cancelLabel:'保留合成条目', confirmLabel:'确认删除合成条目',
  onCancel(){ cancellations++; }, onConfirm(){ confirmations++; }
}));
prompt(false);
await settled(modal());
const choices = () => [...modal().querySelectorAll('.ui-dialog-actions > button')];
const [cancel, confirm] = choices();
check(choices().length === 2 && document.activeElement === cancel, 'focus cancel first');
const positions = () => choices().flatMap(node => {
  const {x, y, width, height} = rect(node);
  return [x, y, width, height];
});
const initial = positions();
for (const [node, choice, caption, name] of [
  [cancel, 'cancel', '取消', '保留合成条目'],
  [confirm, 'confirm', '确认', '确认删除合成条目']
]) {
  check(node.dataset.decision === choice && node.innerText.trim() === caption &&
    node.ariaLabel === name && node.dataset.tooltip === name && !node.querySelector('svg') &&
    node.scrollWidth <= node.clientWidth + 1, name);
}
const row = rect(cancel.parentElement);
near(rect(cancel).width, rect(confirm).width, 'equal decision widths');
near(rect(cancel).height, rect(confirm).height, 'equal decision heights');
near(rect(cancel).top, rect(confirm).top, 'one decision row');
near(rect(cancel).left - row.left, row.right - rect(confirm).right, 'center decisions');
check(rect(confirm).left - rect(cancel).right >= Math.min(0.12 * row.width, 60),
  'space decisions apart');
check(rect(cancel).right < rect(confirm).left && rect(cancel).width > 0, 'cancel before confirm');
prompt(true);
await frame();
check(choices().every(node => node.disabled) && confirm.ariaBusy === 'true', 'pending decisions');
cancel.click();
confirm.click();
check(!confirmations && !cancellations, 'pending clicks blocked');
positions().forEach((value, i) => near(value, initial[i], 'stable pending action'));
prompt(false);
await frame();
positions().forEach((value, i) => near(value, initial[i], 'stable enabled action'));
cancel.focus();
check(document.activeElement === cancel, 'cancel focus restored after pending');
cancel.click();
confirm.focus();
check(document.activeElement === confirm, 'confirm focus');
confirm.click();
check(confirmations === 1 && cancellations === 1, 'distinct choice handlers');
render(null);
check(focused(), 'decision dialog restored trigger focus');
const send = window.fetch;
window.fetch = (url, init) => url === '/console/source.zip'
  ? Promise.resolve(new Response(null, {headers:{'Content-Type':'application/zip'}}))
  : send(url, init);
render(h(SourceLicenseDialog, {onClose(){}}));
await wait(() => modal().querySelectorAll('a[download]').length === 2, 'both downloads');
window.fetch = send;
await settled(modal());
group(modal().querySelector('.ui-dialog-actions'));
for (const [index, type] of ['ZIP','TXT'].entries()) {
  const link = modal().querySelectorAll('.ui-dialog-actions a[download]')[index];
  check(link.ariaLabel.includes(type) && modal().innerText.includes(type), type);
}
""",
        )
