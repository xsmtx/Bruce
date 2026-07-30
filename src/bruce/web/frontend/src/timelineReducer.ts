import type { PendingAction, TimelineItem } from './types'

export type TimelineAction =
  | { type: 'add_user_message'; id: string; text: string }
  | { type: 'add_assistant_placeholder'; id: string }
  | { type: 'update_assistant_chunk'; id: string; text: string }
  | { type: 'assistant_error'; id: string; message: string }
  | { type: 'assistant_done'; id: string }
  | { type: 'upsert_pending_action'; action: PendingAction }
  | { type: 'add_architecture'; id: string; payload: Extract<TimelineItem, { kind: 'architecture' }>['payload'] }
  | { type: 'add_plan'; id: string; payload: Extract<TimelineItem, { kind: 'plan' }>['payload'] }
  | { type: 'add_review'; id: string; payload: Extract<TimelineItem, { kind: 'review' }>['payload'] }
  | { type: 'add_security'; id: string; payload: Extract<TimelineItem, { kind: 'security' }>['payload'] }

export function timelineReducer(state: TimelineItem[], action: TimelineAction): TimelineItem[] {
  switch (action.type) {
    case 'add_user_message':
      return [...state, { kind: 'message', id: action.id, role: 'user', text: action.text, pending: false, error: false }]
    case 'add_assistant_placeholder':
      return [...state, { kind: 'message', id: action.id, role: 'assistant', text: '', pending: true, error: false }]
    case 'update_assistant_chunk':
      return state.map((item) =>
        item.kind === 'message' && item.id === action.id ? { ...item, text: action.text } : item
      )
    case 'assistant_error':
      return state.map((item) =>
        item.kind === 'message' && item.id === action.id
          ? { ...item, text: `Error: ${action.message}`, error: true }
          : item
      )
    case 'assistant_done':
      return state.map((item) =>
        item.kind === 'message' && item.id === action.id ? { ...item, pending: false } : item
      )
    case 'upsert_pending_action': {
      const existingIndex = state.findIndex((item) => item.kind === 'pending-action' && item.id === action.action.id)
      if (existingIndex === -1) {
        return [...state, { kind: 'pending-action', id: action.action.id, action: action.action }]
      }
      return state.map((item, i) => (i === existingIndex ? { kind: 'pending-action', id: action.action.id, action: action.action } : item))
    }
    case 'add_architecture':
      return [...state, { kind: 'architecture', id: action.id, payload: action.payload }]
    case 'add_plan':
      return [...state, { kind: 'plan', id: action.id, payload: action.payload }]
    case 'add_review':
      return [...state, { kind: 'review', id: action.id, payload: action.payload }]
    case 'add_security':
      return [...state, { kind: 'security', id: action.id, payload: action.payload }]
    default:
      return state
  }
}
