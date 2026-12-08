import os
import json
import pytz
import uuid
import zlib
from datetime import datetime, timezone, timedelta
from icalendar import Calendar, Event, vDatetime

# Configuração de caminhos
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CALENDARS_DIR = os.path.join(BASE_DIR, "backend", "calendars")
DOCS_DIR = os.path.join(BASE_DIR, "docs")

# Fuso horário local
LOCAL_TZ = pytz.timezone('America/Sao_Paulo')

def generate_ics_content(data):
    """
    Gera o conteúdo de um arquivo .ics (iCalendar) ultra-compatível com Google Agenda
    """
    cal = Calendar()
    cal.add('prodid', '-//Escala Web Editor//ryse.io//PT')
    cal.add('version', '2.0')
    cal.add('method', 'PUBLISH')
    cal.add('x-wr-calname', f"Escala {data.get('name', 'Trabalho')}")
    cal.add('x-wr-timezone', 'America/Sao_Paulo')
    cal.add('calscale', 'GREGORIAN')

    name = data.get("name", "Funcionario")
    turno = data.get("turno", "N/A")
    month_name = (data.get("month_name") or "").strip()

    status_labels = {
        "FOLGA": ("🌴 Folga", "Folga"),
        "FOLGA_COMPENSACAO": ("🌴 Folga (Compensação)", "Folga de Compensação"),
        "FERIADO": ("🎉 Feriado", "Feriado"),
        "FERIAS": ("🏖️ Férias", "Férias"),
        "DISPENSA_MEDICA": ("🏥 Dispensa Médica", "Dispensa Médica"),
        "AUSENTE": ("⚪ Ausente", "Ausente"),
    }

    # Monta os eventos primeiro para poder derivar timestamps deterministicos.
    eventos = []
    datas_validas = []
    for item in data.get("escala", []):
        status = item.get("status") or "FOLGA"
        data_str = item.get("date")
        hora_inicio = item.get("start_time", "08:00")
        hora_fim = item.get("end_time", "17:00")
        colegas = item.get("colegas") or []

        try:
            data_obj = datetime.strptime(data_str, "%Y-%m-%d").date()
            datas_validas.append(data_obj)

            if status == "TRABALHO":
                start_time_obj = datetime.strptime(hora_inicio, "%H:%M").time()
                end_time_obj = datetime.strptime(hora_fim, "%H:%M").time()

                start_dt = LOCAL_TZ.localize(datetime.combine(data_obj, start_time_obj)).astimezone(timezone.utc)
                end_dt = LOCAL_TZ.localize(datetime.combine(data_obj, end_time_obj)).astimezone(timezone.utc)

                # Ajustar para virada de dia no turno 22x06
                if end_time_obj < start_time_obj:
                    end_dt += timedelta(days=1)

                eventos.append(("TRABALHO", data_str, data_obj, start_dt, end_dt, hora_inicio, hora_fim, colegas))
            else:
                eventos.append((status, data_str, data_obj, None, None, hora_inicio, hora_fim, colegas))
        except Exception as e:
            print(f"Erro ao processar dia {data_str}: {e}")

    if not eventos:
        return cal.to_ical()

    # Timestamps derivados dos dados (nao de "agora"), para que o mesmo JSON
    # sempre gere exatamente o mesmo .ics. Sem isso, todo push gera um commit
    # novo so por causa do DTSTAMP.
    inicio_data = min(datas_validas)
    fim_data = max(datas_validas)
    stamp = LOCAL_TZ.localize(datetime.combine(fim_data, datetime.strptime("23:59", "%H:%M").time())).astimezone(timezone.utc)
    periodo = f"{inicio_data.strftime('%d/%m/%Y')} - {fim_data.strftime('%d/%m/%Y')}"
    safe_name = "".join(c for c in name if c.isalnum())

    for status, data_str, data_obj, start_dt, end_dt, hora_inicio, hora_fim, colegas in eventos:
        event = Event()
        if status == "TRABALHO":
            linhas = [f"Trabalho — {hora_inicio} às {hora_fim} (Turno {turno})"]
            if colegas:
                linhas.append("Com o time: " + ", ".join(colegas))
            linhas.append(f"Mês: {month_name}" if month_name else f"Período: {periodo}")
            descricao = "\n".join(linhas)

            event.add('summary', f'🏢 {name}')
            event.add('description', descricao)
            event.add('dtstart', start_dt)
            event.add('dtend', end_dt)
            event.add('dtstamp', stamp)
            event.add('uid', f"{data_str}-{safe_name}@escala.web.ryse.io")
            event.add('transp', 'OPAQUE')

            hash_input = f"{start_dt.isoformat()}{end_dt.isoformat()}{descricao}"
        else:
            summary_label, desc_label = status_labels.get(status, ("🌴 Folga", "Folga"))
            linhas = [f"{desc_label} — Turno {turno}"]
            if colegas:
                linhas.append("No turno hoje: " + ", ".join(colegas))
            linhas.append(f"Mês: {month_name}" if month_name else f"Período: {periodo}")
            descricao = "\n".join(linhas)

            event.add('summary', summary_label)
            event.add('description', descricao)
            event.add('dtstart', data_obj)
            event.add('dtend', data_obj + timedelta(days=1))
            event.add('dtstamp', stamp)
            event.add('uid', f"{data_str}-{safe_name}-folga@escala.web.ryse.io")
            event.add('transp', 'TRANSPARENT')

            hash_input = f"{data_obj.isoformat()}{summary_label}{descricao}"

        content_hash = zlib.crc32(hash_input.encode("utf-8"))
        sequence_num = content_hash % 100000

        event.add('status', 'CONFIRMED')
        event.add('sequence', sequence_num)
        event.add('last-modified', stamp)

        cal.add_component(event)

    return cal.to_ical()

def pick_principal(json_files):
    """
    Escolhe qual JSON gera o 'calendario.ics' principal.

    Prioridade:
      1. arquivo chamado 'calendario.json'
      2. o JSON modificado mais recentemente (o ultimo publicado)
    """
    principal_name = "calendario.json"
    if principal_name in json_files:
        return principal_name
    newest = max(json_files, key=lambda f: os.path.getmtime(os.path.join(CALENDARS_DIR, f)))
    return newest


def main():
    if not os.path.exists(DOCS_DIR):
        os.makedirs(DOCS_DIR)
    
    if not os.path.exists(CALENDARS_DIR):
        print(f"Diretório {CALENDARS_DIR} não encontrado.")
        return

    # Processar cada JSON no diretório de calendários
    json_files = [f for f in os.listdir(CALENDARS_DIR) if f.endswith(".json")]
    
    if not json_files:
        print("Nenhum arquivo JSON encontrado para processar.")
        return

    principal = pick_principal(json_files)

    for filename in json_files:
        json_path = os.path.join(CALENDARS_DIR, filename)
        ics_filename = filename.replace(".json", ".ics")
        ics_path = os.path.join(DOCS_DIR, ics_filename)
        
        try:
            with open(json_path, "r") as f:
                data = json.load(f)
            
            print(f"Gerando {ics_filename}...")
            ics_content = generate_ics_content(data)
            
            with open(ics_path, "wb") as f:
                f.write(ics_content)
            
            # O calendario.ics principal é sempre gerado (a partir do JSON principal)
            if filename == principal:
                generic_path = os.path.join(DOCS_DIR, "calendario.ics")
                with open(generic_path, "wb") as f:
                    f.write(ics_content)
                print(f"Copiado para calendario.ics (principal: {filename})")

        except Exception as e:
            print(f"Erro ao processar {filename}: {e}")

if __name__ == "__main__":
    main()
