import type { ApiErrorBody, WeatherRequest } from './types'

export class ApiError extends Error {
  readonly status: number
  readonly service?: string
  readonly code?: string
  readonly weatherRequest?: WeatherRequest

  constructor(message: string, status: number, service?: string, body?: ApiErrorBody) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.service = service
    this.code = body?.code
    this.weatherRequest = body?.weather_request
  }
}
