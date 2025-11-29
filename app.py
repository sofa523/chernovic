import os
os.environ['YOLO_VERBOSE'] = 'False'
os.environ['ULTRALYTICS_HUB'] = 'False'

from flask import Flask, render_template, Response, jsonify, request
import cv2
import numpy as np
from core.detector import PeopleDetector
from core.tracker import PeopleTracker
from utils.logger import EventLogger, EventType
from utils.metrics import MetricsCalculator, RiskLevel
import threading
import time
import requests
import json
from datetime import datetime

app = Flask(__name__)

detector = None
tracker = None
logger = None
metrics_calc = None
processing = False
current_frame = None
frame_lock = threading.Lock()

# Конфигурация уведомлений
NOTIFICATION_CONFIG = {
    'webhook_url': 'http://localhost:8000/api/notifications',  # URL для внешних уведомлений
    'sound_alerts': True,
    'admin_notifications': True,
    'risk_level_threshold': 'MEDIUM',
    'api_endpoints': {
        'traffic_lights': 'http://localhost:8000/api/traffic_lights',
        'digital_signs': 'http://localhost:8000/api/digital_signs',
        'security_system': 'http://localhost:8000/api/security'
    }
}

class NotificationSystem:
    """Система уведомлений и оповещений"""
    
    def __init__(self, config):
        self.config = config
        self.last_notification_time = {}
        self.notification_cooldown = 60  # секунды между уведомлениями
        
    def send_violation_alert(self, violation, metrics, zone_type):
        """Отправка уведомления о нарушении"""
        current_time = time.time()
        violation_key = f"{violation['person1']}_{violation['person2']}"
        
        # Проверка кд
        if (violation_key in self.last_notification_time and 
            current_time - self.last_notification_time[violation_key] < self.notification_cooldown):
            return
        
        # Подготовка данных уведомления
        alert_data = {
            'type': 'violation_alert',
            'timestamp': datetime.now().isoformat(),
            'violation': violation,
            'metrics': metrics,
            'zone_type': zone_type,
            'severity': violation.get('violation_severity', 'medium')
        }
        
        # Отправка уведомлений
        if self.config.get('sound_alerts', False):
            self._trigger_sound_alert(alert_data)
            
        if self.config.get('admin_notifications', False):
            self._send_admin_notification(alert_data)
            
        if self.config.get('webhook_url'):
            self._send_webhook_notification(alert_data)
        
        self.last_notification_time[violation_key] = current_time
    
    def send_risk_alert(self, risk_level, metrics, zone_type):
        """Отправка уведомления о высоком уровне риска"""
        if risk_level.value not in ['HIGH', 'MEDIUM']:
            return
            
        alert_data = {
            'type': 'risk_alert',
            'timestamp': datetime.now().isoformat(),
            'risk_level': risk_level.value,
            'metrics': metrics,
            'zone_type': zone_type,
            'message': f'Высокий уровень риска в зоне {zone_type}'
        }
        
        if self.config.get('webhook_url'):
            self._send_webhook_notification(alert_data)
    
    def _trigger_sound_alert(self, alert_data):
        """Активация звукового оповещения"""
        try:
            # В реальной системе здесь был бы код для управления звуком
            print(f"SOUND ALERT: {alert_data['violation']['violation_severity'].upper()} violation detected")
        except Exception as e:
            print(f"Sound alert error: {e}")
    
    def _send_admin_notification(self, alert_data):
        """Отправка уведомления администратору"""
        try:
            # Здесь может быть интеграция с email, SMS или мессенджерами
            message = f"ALERT: Violation in {alert_data['zone_type']} - {alert_data['violation']['distance']:.2f}m"
            print(f"ADMIN NOTIFICATION: {message}")
        except Exception as e:
            print(f"Admin notification error: {e}")
    
    def _send_webhook_notification(self, alert_data):
        """Отправка уведомления через webhook"""
        try:
            response = requests.post(
                self.config['webhook_url'],
                json=alert_data,
                timeout=5
            )
            if response.status_code == 200:
                print(f"Webhook notification sent successfully")
            else:
                print(f"Webhook failed with status {response.status_code}")
        except Exception as e:
            print(f"Webhook error: {e}")
    
    def control_traffic_light(self, status, zone):
        """Управление светофором/сигнализацией"""
        try:
            control_data = {
                'zone': zone,
                'status': status,  # 'green', 'yellow', 'red'
                'timestamp': datetime.now().isoformat()
            }
            
            if self.config['api_endpoints']['traffic_lights']:
                response = requests.post(
                    self.config['api_endpoints']['traffic_lights'],
                    json=control_data,
                    timeout=3
                )
                print(f"Traffic light control: {status} in {zone}")
        except Exception as e:
            print(f"Traffic light control error: {e}")
    
    def update_digital_sign(self, message, zone):
        """Обновление цифрового табло"""
        try:
            sign_data = {
                'zone': zone,
                'message': message,
                'timestamp': datetime.now().isoformat(),
                'priority': 'high' if 'нарушение' in message.lower() else 'normal'
            }
            
            if self.config['api_endpoints']['digital_signs']:
                response = requests.post(
                    self.config['api_endpoints']['digital_signs'],
                    json=sign_data,
                    timeout=3
                )
                print(f"Digital sign updated: {message}")
        except Exception as e:
            print(f"Digital sign error: {e}")

class APIManager:
    """Менеджер API для внешней интеграции"""
    
    def __init__(self):
        self.connected_systems = {}
        self.api_keys = self._load_api_keys()
    
    def _load_api_keys(self):
        """Загрузка API ключей (в реальной системе из безопасного хранилища)"""
        return {
            'security_system': 'sec_key_12345',
            'building_management': 'bld_key_67890',
            'analytics_dashboard': 'ana_key_54321'
        }
    
    def validate_api_key(self, api_key):
        """Валидация API ключа"""
        return api_key in self.api_keys.values()
    
    def register_system(self, system_name, endpoint, api_key):
        """Регистрация внешней системы"""
        if self.validate_api_key(api_key):
            self.connected_systems[system_name] = {
                'endpoint': endpoint,
                'last_seen': datetime.now(),
                'status': 'connected'
            }
            return True
        return False
    
    def broadcast_metrics(self, metrics_data):
        """Рассылка метрик подключенным системам"""
        for system_name, system_info in self.connected_systems.items():
            try:
                response = requests.post(
                    f"{system_info['endpoint']}/metrics",
                    json=metrics_data,
                    timeout=2
                )
                if response.status_code == 200:
                    self.connected_systems[system_name]['last_seen'] = datetime.now()
            except Exception as e:
                print(f"Broadcast to {system_name} failed: {e}")
                self.connected_systems[system_name]['status'] = 'disconnected'

def initialize_components():
    """Инициализация компонентов"""
    global detector, tracker, logger, metrics_calc, notification_system, api_manager
    
    if detector is None:
        detector = PeopleDetector()
    
    if tracker is None:
        tracker = PeopleTracker()
    
    if logger is None:
        logger = EventLogger()
    
    if metrics_calc is None:
        metrics_calc = MetricsCalculator()
    
    # Инициализация новых систем
    if 'notification_system' not in globals():
        globals()['notification_system'] = NotificationSystem(NOTIFICATION_CONFIG)
    
    if 'api_manager' not in globals():
        globals()['api_manager'] = APIManager()

initialize_components()

# Глобальные метрики
current_metrics = {
    'people_count': 0,
    'violations_count': 0,
    'density': 0.0,
    'risk_level': 'Низкий',
    'active_violations': [],
    'movement_metrics': {},
    'zone_type': 'default',
    'timestamp': datetime.now().isoformat()
}

# История для анализа трендов
metrics_history = []
MAX_HISTORY_SIZE = 1000

def process_video_stream():
    """Обработка видеопотока в отдельном потоке"""
    global processing, current_frame, current_metrics, metrics_history
    
    # Тестовое видео или камера
    if request.json and request.json.get('video_source') == 'camera':
        cap = cv2.VideoCapture(0)
    else:
        cap = None
    
    frame_count = 0
    last_broadcast_time = time.time()
    
    while processing:
        if cap and cap.isOpened():
            ret, frame = cap.read()
            if not ret:
                break
        else:
            # Тестовый кадр с движущимися объектами
            frame = generate_test_frame(frame_count)
            time.sleep(0.04)  # примерно 25 FPS
        
        # Детекция и трекинг
        detections = detector.detect(frame)
        tracks = tracker.update(detections, frame)
        
        # Расчет метрик движения
        movement_metrics = metrics_calc.calculate_movement_metrics(tracks)
        
        # Расчет расстояний и нарушений с учетом контекста зоны
        distances, violations = metrics_calc.calculate_pairwise_distances(
            tracks, frame.shape[:2], movement_metrics
        )
        
        # Определение типа зоны
        zone_type = metrics_calc.zone_analyzer.detect_zone_type(
            tracks, frame.shape[:2], movement_metrics
        )
        
        density = metrics_calc.calculate_density(len(tracks))
        risk_level = metrics_calc.assess_risk_level(len(violations), density, zone_type.value)
        
        # Фильтрация реальных нарушений
        real_violations = [v for v in violations if v.get('is_real_violation', False)]
        
        # Обновление глобальных метрик
        current_metrics.update({
            'people_count': len(tracks),
            'violations_count': len(real_violations),
            'density': density,
            'risk_level': risk_level.value,
            'active_violations': real_violations[:10],
            'movement_metrics': movement_metrics,
            'zone_type': zone_type.value,
            'timestamp': datetime.now().isoformat(),
            'total_violations_detected': len(violations),
            'false_positives': len(violations) - len(real_violations)
        })
        
        # Логирование и уведомления
        if real_violations:
            for violation in real_violations[:3]:
                logger.log_event(
                    EventType.VIOLATION,
                    f"Нарушение дистанции: {violation['distance']:.2f}м в зоне {zone_type.value}",
                    violation,
                    [violation['person1'], violation['person2']]
                )
                
                # Отправка уведомления о реальном нарушении
                notification_system.send_violation_alert(violation, current_metrics, zone_type.value)
        
        # Уведомление о высоком уровне риска
        if risk_level in [RiskLevel.HIGH, RiskLevel.MEDIUM]:
            notification_system.send_risk_alert(risk_level, current_metrics, zone_type.value)
            
            # Управление светофорами и знаками при высоком риске
            if risk_level == RiskLevel.HIGH:
                notification_system.control_traffic_light('red', zone_type.value)
                notification_system.update_digital_sign(
                    f"ВНИМАНИЕ: Высокая плотность в {zone_type.value}", 
                    zone_type.value
                )
        
        # Сохранение в историю
        metrics_history.append(current_metrics.copy())
        if len(metrics_history) > MAX_HISTORY_SIZE:
            metrics_history.pop(0)
        
        # Рассылка метрик внешним системам (каждые 5 секунд)
        if time.time() - last_broadcast_time > 5:
            api_manager.broadcast_metrics(current_metrics)
            last_broadcast_time = time.time()
        
        # Визуализация
        result_frame = tracker.draw_tracks(frame, tracks)
        
        # Отрисовка нарушений
        for violation in real_violations[:5]:
            track1 = next((t for t in tracks if t['track_id'] == violation['person1']), None)
            track2 = next((t for t in tracks if t['track_id'] == violation['person2']), None)
            
            if track1 and track2:
                # Линия между нарушителями
                cv2.line(result_frame, track1['center'], track2['center'], (0, 0, 255), 2)

                # Текст с расстоянием
                mid_point = (
                    (track1['center'][0] + track2['center'][0]) // 2,
                    (track1['center'][1] + track2['center'][1]) // 2
                )
                
                cv2.putText(
                    result_frame, f"{violation['distance']:.1f}m", 
                    mid_point, cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 0, 255), 1
                )
                
                # Подпись о типе нарушения
                context_data = metrics_calc.get_violation_context_data(violation)
                explanation = context_data.get('explanation', '')
                short_explanation = explanation[:50] + "..." if len(explanation) > 50 else explanation
                
                cv2.putText(
                    result_frame, short_explanation,
                    (mid_point[0], mid_point[1] + 15), 
                    cv2.FONT_HERSHEY_SIMPLEX, 0.3, (0, 0, 255), 1
                )
        
        # Отображение метрик на кадре
        draw_metrics_on_frame(result_frame, current_metrics, zone_type.value)
        
        # Обновление текущего кадра
        with frame_lock:
            _, buffer = cv2.imencode('.jpg', result_frame)
            current_frame = buffer.tobytes()
        
        frame_count += 1
    
    if cap:
        cap.release()

def draw_metrics_on_frame(frame, metrics, zone_type):
    """Отрисовка метрик на кадре"""
    y_offset = 30
    line_height = 25
    
    metrics_text = [
        f"Люди: {metrics['people_count']}",
        f"Нарушения: {metrics['violations_count']}",
        f"Плотность: {metrics['density']:.1f} чел/м²",
        f"Риск: {metrics['risk_level']}",
        f"Зона: {zone_type}"
    ]
    
    for i, text in enumerate(metrics_text):
        cv2.putText(
            frame, text,
            (10, y_offset + i * line_height),
            cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 2
        )
        cv2.putText(
            frame, text,
            (10, y_offset + i * line_height),
            cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 0, 0), 1
        )

def generate_test_frame(frame_count):
    """Генерация тестового кадра с движущимися объектами"""
    frame = np.ones((480, 640, 3), dtype=np.uint8) * 128
    
    # Движущиеся объекты для тестирования
    objects = [
        {'pos': (100 + frame_count % 200, 100), 'size': (50, 100), 'color': (0, 255, 0)},
        {'pos': (300, 150 + (frame_count * 2) % 100), 'size': (60, 120), 'color': (255, 0, 0)},
        {'pos': (200 + frame_count % 150, 300), 'size': (70, 130), 'color': (0, 0, 255)},
    ]
    
    for obj in objects:
        x, y = obj['pos']
        w, h = obj['size']
        cv2.rectangle(frame, (x, y), (x + w, y + h), obj['color'], -1)
    
    return frame

@app.route('/')
def index():
    return render_template('index.html')

def generate_frames():
    """Генератор кадров для видеопотока"""
    while True:
        with frame_lock:
            if current_frame is not None:
                yield (b'--frame\r\n'
                       b'Content-Type: image/jpeg\r\n\r\n' + current_frame + b'\r\n')
        time.sleep(0.04)

@app.route('/video_feed')
def video_feed():
    return Response(generate_frames(),
                    mimetype='multipart/x-mixed-replace; boundary=frame')

# Основные API endpoints
@app.route('/api/start_processing', methods=['POST'])
def start_processing():
    global processing
    if not processing:
        processing = True
        thread = threading.Thread(target=process_video_stream)
        thread.daemon = True
        thread.start()
        return jsonify({'status': 'started', 'message': 'Обработка запущена'})
    return jsonify({'status': 'already_running', 'message': 'Обработка уже запущена'})

@app.route('/api/stop_processing', methods=['POST'])
def stop_processing():
    global processing
    processing = False
    return jsonify({'status': 'stopped', 'message': 'Обработка остановлена'})

@app.route('/api/metrics')
def get_metrics():
    return jsonify(current_metrics)

@app.route('/api/violations')
def get_violations():
    return jsonify(current_metrics.get('active_violations', []))

@app.route('/api/events')
def get_events():
    events = logger.get_recent_events(10)
    return jsonify(events)

@app.route('/api/update_settings', methods=['POST'])
def update_settings():
    data = request.json
    if data.get('confidence'):
        detector.confidence = float(data['confidence'])
    return jsonify({'status': 'updated', 'message': 'Настройки обновлены'})

# Новые API endpoints для интеграции
@app.route('/api/system/register', methods=['POST'])
def register_system():
    """Регистрация внешней системы"""
    data = request.json
    system_name = data.get('system_name')
    endpoint = data.get('endpoint')
    api_key = data.get('api_key')
    
    if api_manager.register_system(system_name, endpoint, api_key):
        return jsonify({'status': 'registered', 'message': f'Система {system_name} зарегистрирована'})
    else:
        return jsonify({'status': 'error', 'message': 'Неверный API ключ'}), 401

@app.route('/api/system/connected')
def get_connected_systems():
    """Получение списка подключенных систем"""
    return jsonify(api_manager.connected_systems)

@app.route('/api/notifications/config', methods=['GET', 'POST'])
def manage_notification_config():
    """Управление конфигурацией уведомлений"""
    if request.method == 'GET':
        return jsonify(NOTIFICATION_CONFIG)
    else:
        data = request.json
        NOTIFICATION_CONFIG.update(data)
        return jsonify({'status': 'updated', 'config': NOTIFICATION_CONFIG})

@app.route('/api/analysis/history')
def get_analysis_history():
    """Получение истории анализа"""
    hours = request.args.get('hours', 1, type=int)
    cutoff_time = datetime.now().timestamp() - hours * 3600
    
    filtered_history = [
        m for m in metrics_history 
        if datetime.fromisoformat(m['timestamp']).timestamp() > cutoff_time
    ]
    
    return jsonify({
        'history': filtered_history,
        'total_records': len(filtered_history),
        'time_range_hours': hours
    })

@app.route('/api/zones/config', methods=['GET', 'POST'])
def manage_zones_config():
    """Управление конфигурацией зон"""
    if request.method == 'GET':
        zones_config = metrics_calc.get_zone_thresholds()
        return jsonify(zones_config)
    else:
        data = request.json
        # Обновление конфигурации зон
        try:
            with open('config/zones.json', 'w', encoding='utf-8') as f:
                json.dump(data, f, indent=2, ensure_ascii=False)
            return jsonify({'status': 'updated', 'message': 'Конфигурация зон обновлена'})
        except Exception as e:
            return jsonify({'status': 'error', 'message': str(e)}), 500

@app.route('/api/feedback/false_positive', methods=['POST'])
def report_false_positive():
    """Отметка ложного срабатывания для обучения системы"""
    data = request.json
    violation_data = data.get('violation_data')
    
    if violation_data:
        metrics_calc.mark_false_positive(violation_data)
        logger.log_event(
            EventType.INFO,
            "Ложное срабатывание отмечено оператором",
            violation_data
        )
        return jsonify({'status': 'recorded', 'message': 'Ложное срабатывание записано'})
    else:
        return jsonify({'status': 'error', 'message': 'Отсутствуют данные о нарушении'}), 400

@app.route('/api/control/traffic_light', methods=['POST'])
def control_traffic_light():
    """Ручное управление светофором"""
    data = request.json
    status = data.get('status')
    zone = data.get('zone', 'default')
    
    notification_system.control_traffic_light(status, zone)
    return jsonify({'status': 'controlled', 'message': f'Светофор в зоне {zone} установлен в {status}'})

@app.route('/api/control/digital_sign', methods=['POST'])
def control_digital_sign():
    """Ручное управление цифровым табло"""
    data = request.json
    message = data.get('message')
    zone = data.get('zone', 'default')
    
    notification_system.update_digital_sign(message, zone)
    return jsonify({'status': 'updated', 'message': f'Табло в зоне {zone} обновлено'})

@app.route('/api/health')
def health_check():
    """Проверка здоровья системы"""
    system_status = {
        'processing': processing,
        'components_initialized': all([
            detector is not None,
            tracker is not None,
            logger is not None,
            metrics_calc is not None
        ]),
        'connected_systems': len(api_manager.connected_systems),
        'last_metrics_timestamp': current_metrics.get('timestamp'),
        'memory_usage_mb': get_memory_usage(),
        'uptime_seconds': get_uptime()
    }
    
    return jsonify(system_status)

def get_memory_usage():
    """Получение использования памяти"""
    try:
        import psutil
        process = psutil.Process()
        return process.memory_info().rss / 1024 / 1024  # MB
    except ImportError:
        return 0

def get_uptime():
    """Получение времени работы"""
    return time.time() - app_start_time

# Инициализация при запуске
app_start_time = time.time()

if __name__ == '__main__':
    print("Запуск Flask приложения с расширенным API")
    print("Откройте: http://localhost:5000")
    print("Доступные API endpoints:")
    print("  GET  /api/metrics - текущие метрики")
    print("  GET  /api/violations - активные нарушения") 
    print("  GET  /api/events - лог событий")
    print("  GET  /api/analysis/history - история анализа")
    print("  POST /api/feedback/false_positive - отчет о ложном срабатывании")
    print("  POST /api/system/register - регистрация внешней системы")
    print("  POST /api/control/traffic_light - управление светофором")
    print("  GET  /api/health - проверка здоровья системы")
    
    app.run(host='0.0.0.0', port=5000, debug=False)