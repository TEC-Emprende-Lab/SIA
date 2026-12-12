// El servidor SIA valida la concesión en cada petición. No interpretar ni
// sustituir un valor inválido aquí: debe llegar a la API y ser rechazado.
export function forwardActiveRole(headers: Pick<Headers, 'get'>): Record<string, string> {
  const value = headers.get('X-SIA-Active-Role')
  return value === null ? {} : { 'X-SIA-Active-Role': value }
}
