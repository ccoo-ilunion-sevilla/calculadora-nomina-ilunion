#!/usr/bin/env python3
"""Fusiona los consolidados (REGJOR / TC2) en tu archivo de afiliados, igual que el boton
«Actualizar desde la carpeta» de la app. NUNCA toca el archivo original: escribe uno nuevo.

Uso:
  python3 fusionar_afiliados.py ENTRADA.json CARPETA_DOCUMENTACION SALIDA.json
"""
import json, os, sys, unicodedata, datetime

MESES_ES = ['ENERO','FEBRERO','MARZO','ABRIL','MAYO','JUNIO','JULIO','AGOSTO','SEPTIEMBRE','OCTUBRE','NOVIEMBRE','DICIEMBRE']
CARPETA = [
    ('02_Registro_Jornada_REGJOR', 'REGJOR_consolidado.json'),
    ('02_Registro_Jornada_REGJOR', 'REGJOR_detalle.json'),
    ('01_TC1_TC2_Seguridad_Social', 'TC2_consolidado.json'),
    ('01_TC1_TC2_Seguridad_Social', 'TC2_detalle.json'),
]


def clave_nombre(s):
    s = unicodedata.normalize('NFD', s or '')
    s = ''.join(c for c in s if not 0x300 <= ord(c) <= 0x36f)
    return ' '.join(s.upper().split())


def clave_dni(v):
    return ''.join(c for c in (v or '').upper() if c.isdigit() or ('A' <= c <= 'Z'))


def periodo_de_texto(txt):
    p = (txt or '').strip().split()
    if len(p) != 2 or not p[1].isdigit() or len(p[1]) != 4:
        return ''
    try:
        i = MESES_ES.index(clave_nombre(p[0]))
    except ValueError:
        return ''
    return '%s-%02d' % (p[1], i + 1)


def texto_mes(k):
    a, m = k.split('-')
    n = MESES_ES[int(m) - 1]
    return n[0] + n[1:].lower() + ' ' + a


def es_mes_reciente(actual, nuevo):
    pa, pn = periodo_de_texto(actual), periodo_de_texto(nuevo)
    return (not pa) or (not pn) or pn >= pa


def anotar(a, mes_texto, datos):
    k = periodo_de_texto(mes_texto)
    if not k:
        return
    h = a.setdefault('historial', {})
    h.setdefault(k, {}).update(datos)


def generar_caf(apellidos, nombre):
    ap = clave_nombre(apellidos).split()
    no = clave_nombre(nombre).split()
    a1 = (ap[0] if ap else '')[:2].ljust(2, 'X')
    a2 = (ap[1][:2] if len(ap) > 1 else (ap[0] if ap else '')[2:4]).ljust(2, 'X')
    return a1 + a2 + ((no[0] if no else 'X')[:1])


def restaurar(a, motivo):
    a.pop('eliminado', None)
    a.pop('fechaEliminado', None)
    partes = [x for x in (a.get('notas') or '').split(' · ') if x]
    partes.append('Reincorporado/a a la lista el %s: %s' % (datetime.date.today().isoformat(), motivo))
    a['notas'] = ' · '.join(partes)


def aplicar_regjor(afiliados, datos):
    num_index, name_index = {}, {}
    for a in afiliados:
        if a.get('numEmpleado'):
            num_index[str(a['numEmpleado'])] = a
        name_index[clave_nombre('%s, %s' % (a.get('apellidos', ''), a.get('nombre', '')))] = a
    casados, sin_casar, anot = set(), set(), 0
    claves = sorted(datos['meses'].keys())
    for k in claves:
        mes = datos['meses'][k] or {}
        mes_texto = mes.get('etiqueta') or texto_mes(k)
        vistos = set()
        for num, t in (mes.get('trabajadores') or {}).items():
            t = t or {}
            target = num_index.get(str(num)) or name_index.get(clave_nombre(t.get('nombre', '')))
            if target is None:
                sin_casar.add(num)
                continue
            vistos.add(id(target))
            casados.add(id(target))
            if not target.get('numEmpleado'):
                target['numEmpleado'] = str(num)
            bif, bia = t.get('bajaIF') or 0, t.get('bajaIA') or 0
            total = t.get('total')
            anotar(target, mes_texto, {'jornada': True, 'horas': total if total is not None else None, 'bajaIF': bif, 'bajaIA': bia})
            anot += 1
            if es_mes_reciente(target.get('jornadaMes'), mes_texto):
                target['jornadaEncontrada'] = True
                target['jornadaMes'] = mes_texto
                target['bajaIF'], target['bajaIA'], target['bajaMes'] = bif, bia, mes_texto
        if mes.get('completo') is True:
            for a in afiliados:
                if id(a) in vistos:
                    continue
                anotar(a, mes_texto, {'jornada': False, 'horas': None, 'bajaIF': 0, 'bajaIA': 0})
                if es_mes_reciente(a.get('jornadaMes'), mes_texto):
                    a['jornadaEncontrada'] = False
                    a['jornadaMes'] = mes_texto
                    a['bajaIF'], a['bajaIA'], a['bajaMes'] = 0, 0, mes_texto
    return '%d meses (%s..%s); %d personas con datos, %d registros; %d nº de empleado no estan en tu lista' % (
        len(claves), claves[0] if claves else '-', claves[-1] if claves else '-', len(casados), anot, len(sin_casar))


def aplicar_tc2_periodo(afiliados, dnis, cafs, mes_texto):
    reinc = 0
    for a in afiliados:
        enc = clave_dni(a.get('dni')) in dnis
        if not enc and clave_dni(a.get('dni')).startswith('SINDNI') and generar_caf(a.get('apellidos'), a.get('nombre')) in cafs:
            enc = True
        anotar(a, mes_texto, {'cotiza': enc})
        if es_mes_reciente(a.get('cotizacionMes'), mes_texto):
            g = (a.get('historial') or {}).get(periodo_de_texto(mes_texto))
            a['cotizacionEncontrada'] = g['cotiza'] if g and g.get('cotiza') is not None else enc
            a['cotizacionMes'] = mes_texto
        if enc and a.get('eliminado'):
            restaurar(a, 'vuelve a cotizar en el TC2 de %s' % mes_texto)
            reinc += 1
    return reinc


def aplicar_tc2(afiliados, d):
    claves = sorted((d.get('periodos') or {}).keys())
    fiables = [k for k in claves if d['periodos'][k].get('fiable') is not False]
    if not fiables:
        return 'TC2: ningun periodo fiable'
    ultimo = fiables[-1]
    for k in fiables:
        dnis = set(clave_dni(x) for x in d['periodos'][k].get('dnis') or [])
        cafs = set(d['periodos'][k].get('cafs') or [])
        for a in afiliados:
            dni = clave_dni(a.get('dni'))
            cotiza = dni in dnis or (dni.startswith('SINDNI') and generar_caf(a.get('apellidos'), a.get('nombre')) in cafs)
            anotar(a, texto_mes(k), {'cotiza': cotiza})
    u = d['periodos'][ultimo]
    reinc = aplicar_tc2_periodo(afiliados, set(clave_dni(x) for x in u.get('dnis') or []), set(u.get('cafs') or []), texto_mes(ultimo))
    return '%d periodos fiables (%s..%s); situacion actual = %s; %d reincorporados desde eliminados' % (
        len(fiables), fiables[0], ultimo, texto_mes(ultimo), reinc)


def contenido(afiliados, det_j, det_t):
    lista = json.dumps(afiliados, indent=2, ensure_ascii=False)
    if not det_j and not det_t:
        return lista
    comp = lambda x: json.dumps(x, ensure_ascii=False, separators=(',', ':')) if x is not None else 'null'
    return '{\n"tipo": "afiliados_ccoo",\n"version": 2,\n"afiliados": ' + lista + ',\n"detalleJornada": ' + comp(det_j) + ',\n"detalleTc2": ' + comp(det_t) + '\n}'


CAMPOS_PERMITIDOS = {'historial', 'jornadaMes', 'jornadaEncontrada', 'bajaIF', 'bajaIA', 'bajaMes',
                     'cotizacionMes', 'cotizacionEncontrada', 'numEmpleado', 'eliminado', 'fechaEliminado', 'notas'}


def verificar(antes, despues):
    """Comprueba que no se ha perdido nada. Devuelve lista de problemas."""
    p = []
    if len(antes) != len(despues):
        p.append('distinto numero de afiliados: %d -> %d' % (len(antes), len(despues)))
        return p
    for x, y in zip(antes, despues):
        if x.get('dni') != y.get('dni'):
            p.append('cambia el orden o el DNI')
            break
        for c in set(x) | set(y):
            if c in CAMPOS_PERMITIDOS:
                continue
            if x.get(c) != y.get(c):
                p.append('campo %s cambiado en %s' % (c, x.get('dni')))
        for mes, v in (x.get('historial') or {}).items():
            n = (y.get('historial') or {}).get(mes)
            if n is None:
                p.append('mes %s perdido en %s' % (mes, x.get('dni')))
            else:
                for c in v:
                    if c not in n:
                        p.append('dato %s/%s perdido en %s' % (mes, c, x.get('dni')))
    return p[:20]


def main():
    if len(sys.argv) != 4:
        print(__doc__)
        sys.exit(2)
    ent, carpeta, sal = sys.argv[1:]
    if os.path.abspath(ent) == os.path.abspath(sal):
        print('ERROR: la salida no puede ser el mismo archivo que la entrada.')
        sys.exit(1)
    if os.path.exists(sal):
        print('ERROR: ya existe %s; elige otro nombre de salida.' % sal)
        sys.exit(1)
    with open(ent, encoding='utf-8') as f:
        raw = json.load(f)
    if isinstance(raw, list):
        afiliados, det_j, det_t = raw, None, None
    else:
        afiliados, det_j, det_t = raw['afiliados'], raw.get('detalleJornada'), raw.get('detalleTc2')
    original = json.loads(json.dumps(afiliados))
    leidos = []
    for sub, nom in CARPETA:
        ruta = os.path.join(carpeta, sub, nom)
        if os.path.exists(ruta):
            with open(ruta, encoding='utf-8') as f:
                leidos.append((nom, json.load(f)))
            print('  leido %s (%s)' % (nom, datetime.datetime.fromtimestamp(os.path.getmtime(ruta)).strftime('%d/%m/%Y %H:%M')))
        else:
            print('  NO ENCONTRADO %s' % ruta)
    for nom, d in leidos:
        if d.get('tipo') == 'regjor_detalle':
            det_j = ({**det_j, **d, 'codigos': {**(det_j.get('codigos') or {}), **(d.get('codigos') or {})},
                      'meses': {**det_j['meses'], **d['meses']}} if det_j else d)
        elif d.get('tipo') == 'tc2_detalle':
            det_t = ({**det_t, **d, 'periodos': {**det_t['periodos'], **d['periodos']}} if det_t else d)
    for nom, d in leidos:
        if d.get('tipo') == 'regjor_consolidado':
            print('REGJOR:', aplicar_regjor(afiliados, d))
    for nom, d in leidos:
        if d.get('tipo') == 'tc2_consolidado':
            print('TC2:', aplicar_tc2(afiliados, d))
    problemas = verificar(original, afiliados)
    if problemas:
        print('\nPROBLEMAS DE VERIFICACION (no se escribe nada):')
        for x in problemas:
            print(' -', x)
        sys.exit(1)
    texto = contenido(afiliados, det_j, det_t)
    json.loads(texto)  # que sea JSON valido
    with open(sal, 'w', encoding='utf-8') as f:
        f.write(texto)
    meses = set()
    for a in afiliados:
        meses |= set((a.get('historial') or {}).keys())
    print('\nOK. %d afiliados. Historial hasta %s.' % (len(afiliados), max(meses) if meses else '-'))
    if det_j:
        print('Detalle jornada: %s..%s' % (min(det_j['meses']), max(det_j['meses'])))
    if det_t:
        print('Detalle TC2: %s..%s' % (min(det_t['periodos']), max(det_t['periodos'])))
    print('Escrito: %s (%d bytes). El original NO se ha tocado.' % (sal, os.path.getsize(sal)))


if __name__ == '__main__':
    main()
