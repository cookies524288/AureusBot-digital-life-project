export const streams = {
  drawing: {
    Messages: 'article header strong div span time i',
    Composer: 'form label span',
    EventStream: 'article header strong span div section h2 p',
  },
  styles: { Messages: './messages.css', Composer: './composer.css', EventStream: './event-stream.css' },
  layouts: {
    messages: { roots: 'ui-message-feed ui-message ui-message-body ui-message-avatar ui-message-bubble ui-message-time ui-typing ui-connection', children: 'ui-badge' },
    composer: { roots: 'ui-composer', children: 'ui-textarea ui-btn ui-icon' },
    'event-stream': { roots: 'ui-events ui-event ui-event-group ui-event-meta ui-event-body ui-event-boundary ui-event-filters', children: 'ui-btn ui-select ui-button-group' },
  },
}
