import {useEffect, useRef} from 'react'
import {init, use, type ECharts, type EChartsCoreOption} from 'echarts/core'
import {BarChart, LineChart, PieChart} from 'echarts/charts'
import {GridComponent, LegendComponent, TooltipComponent, DataZoomComponent, AriaComponent} from 'echarts/components'
import {CanvasRenderer} from 'echarts/renderers'
import {ImageDown} from 'lucide-react'

use([BarChart, LineChart, PieChart, GridComponent, LegendComponent, TooltipComponent, DataZoomComponent, AriaComponent, CanvasRenderer])

export function Chart({title, option, empty}: {title: string; option: EChartsCoreOption; empty?: boolean}) {
  const target = useRef<HTMLDivElement>(null)
  const instance = useRef<ECharts | null>(null)
  useEffect(() => {
    if (!target.current) return
    const chart = init(target.current)
    instance.current = chart
    const observer = new ResizeObserver(() => chart.resize())
    observer.observe(target.current)
    return () => {observer.disconnect(); chart.dispose(); instance.current = null}
  }, [empty])
  useEffect(() => {
    instance.current?.setOption({aria: {enabled: true}, color: ['#08786e', '#2977a8', '#c28b38', '#6554a1', '#bc6254',
      '#3e919f', '#66823d', '#48597b', '#94567e', '#6d737c'], ...option}, {notMerge: true})
  }, [option, empty])

  function download() {
    const url = instance.current?.getDataURL({type: 'png', pixelRatio: 2, backgroundColor: '#fff'})
    if (!url) return
    const link = document.createElement('a')
    link.href = url
    link.download = title.toLocaleLowerCase().replace(/[^\p{L}0-9]+/gu, '-') + '.png'
    link.click()
  }
  return <div className="bi-chart">
    <div className="section-heading"><h3>{title}</h3><button className="button small" disabled={empty} onClick={download}><ImageDown size={15}/> PNG</button></div>
    {empty ? <p className="loading">Nenhum dado disponível para o gráfico.</p> : <div className="chart-host" ref={target} role="img" aria-label={title}/>}
  </div>
}
