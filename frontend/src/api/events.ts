// POST + fetch keeps the JWT out of URLs. Network chunks can split UTF-8 and CRLF.
export async function* streamEvents(response: Response) {
  if (!response.body || !response.headers.get('content-type')?.includes('text/event-stream')) {
    throw new Error('服务器未返回事件流')
  }
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader()
  let buffer = ''
  try {
    while (true) {
      const { done, value } = await reader.read()
      if (done) break
      buffer += value
      const frames = buffer.split(/\r?\n\r?\n/)
      buffer = frames.pop()!
      for (const frame of frames) {
        const lines = frame.split(/\r?\n/)
        const event = lines.find(line => line.startsWith('event:'))?.slice(6).trim()
        if (!event) continue
        const json = lines.filter(line => line.startsWith('data:')).map(line => line.slice(5)).join('\n')
        const data = JSON.parse(json)
        if (event === 'error') throw new Error(data.message || '请求中断')
        const id = lines.find(line => line.startsWith('id:'))?.slice(3).trim()
        yield { event, data, id }
        if (event === 'run_finished') return
        if (event === 'done' || event === 'workflow_completed' || event === 'workflow_error') return
      }
    }
    throw new Error('连接中断，请刷新查看已保存的结果')
  } finally {
    await reader.cancel().catch(() => {})
    reader.releaseLock()
  }
}
