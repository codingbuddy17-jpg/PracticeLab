import api from './client'
import { deviceId } from '../hooks/useDeviceId'

/** The join link (backend services/join_link): looks up a person's OWN existing code. */
export type JoinModule = 'practicelab' | 'auditor' | 'assessment'

export interface JoinStatus {
  open: boolean
  link_code: string | null
  pin: string | null
  opened_by: string | null
  opened_at: string | null
  expires_at: string | null
  people: number
  with_employee_id: number
  without_employee_id: number
  joined: number
  not_joined: number
  refused: number
  flagged: number
}

export async function getJoinStatus(module: JoinModule, batchId: number) {
  const { data } = await api.get(`/joining/manage/${module}/${batchId}`)
  return data as JoinStatus
}

export async function openJoining(module: JoinModule, batchId: number, by: string) {
  const { data } = await api.post(`/joining/manage/${module}/${batchId}/open`, { by })
  return data as JoinStatus
}

export async function closeJoining(module: JoinModule, batchId: number, by: string) {
  const { data } = await api.post(`/joining/manage/${module}/${batchId}/close`, { by })
  return data as JoinStatus
}

export async function getJoinInfo(linkCode: string) {
  const { data } = await api.get(`/joining/${linkCode}`)
  return data as { module: JoinModule; batch_name: string; open: boolean }
}

export async function joinWithPin(linkCode: string, empId: string, pin: string) {
  const { data } = await api.post(`/joining/${linkCode}`, { emp_id: empId, pin, device: deviceId() })
  return data as { name: string; token: string; module: JoinModule; path: string }
}
