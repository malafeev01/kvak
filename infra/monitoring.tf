# Monitoring from outside the server. The watchdog reports pipeline problems itself (services/watchdog/health.py);
# these alarms cover what it cannot: the server, Docker, the database or the timers being down.
#
#   - Kvak/ScanAgeMinutes: minutes since the last finished scan, sent every 5 minutes by deploy/heartbeat.sh
#     (kvak-stats.timer). Too old, or missing for 15 minutes (server/DB/timer dead) -> alarm.
#   - EC2 status checks: AWS recovers the instance (system check) or reboots it (instance check).
#
# Alarms go to an SNS topic and from there to the admin chat in Telegram (lambda/alarm_telegram.py), both when they
# fire and when they are OK again. No e-mail.

resource "aws_sns_topic" "alarms" {
  name = "${var.name}-alarms"
}

data "archive_file" "alarm_telegram" {
  type        = "zip"
  source_file = "${path.module}/lambda/alarm_telegram.py"
  output_path = "${path.module}/.build/alarm_telegram.zip"
}

resource "aws_iam_role" "alarm_telegram" {
  name = "${var.name}-alarm-telegram"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "lambda.amazonaws.com" }
      Action    = "sts:AssumeRole"
    }]
  })
}

resource "aws_iam_role_policy_attachment" "alarm_telegram_logs" {
  role       = aws_iam_role.alarm_telegram.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole"
}

resource "aws_iam_role_policy" "alarm_telegram" {
  name = "kvak-alarm-telegram"
  role = aws_iam_role.alarm_telegram.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect = "Allow"
      Action = "ssm:GetParameter"
      Resource = [for p in ["TELEGRAM_BOT_TOKEN", "FEEDBACK_CHAT_ID"] :
      "arn:aws:ssm:${var.region}:${local.account_id}:parameter${local.param_prefix}/${p}"]
    }]
  })
}

resource "aws_cloudwatch_log_group" "alarm_telegram" {
  name              = "/aws/lambda/${var.name}-alarm-telegram"
  retention_in_days = 14
}

resource "aws_lambda_function" "alarm_telegram" {
  function_name    = "${var.name}-alarm-telegram"
  role             = aws_iam_role.alarm_telegram.arn
  runtime          = "python3.12"
  handler          = "alarm_telegram.handler"
  filename         = data.archive_file.alarm_telegram.output_path
  source_code_hash = data.archive_file.alarm_telegram.output_base64sha256
  memory_size      = 128
  timeout          = 15

  environment {
    variables = { PARAM_PREFIX = local.param_prefix }
  }

  depends_on = [aws_cloudwatch_log_group.alarm_telegram]
}

resource "aws_lambda_permission" "alarm_telegram" {
  statement_id  = "sns"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.alarm_telegram.function_name
  principal     = "sns.amazonaws.com"
  source_arn    = aws_sns_topic.alarms.arn
}

resource "aws_sns_topic_subscription" "alarm_telegram" {
  topic_arn = aws_sns_topic.alarms.arn
  protocol  = "lambda"
  endpoint  = aws_lambda_function.alarm_telegram.arn
}

# the server sends the heartbeat metric (only into the Kvak namespace)
resource "aws_iam_role_policy" "instance_metrics" {
  name = "kvak-heartbeat"
  role = aws_iam_role.instance.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Action    = "cloudwatch:PutMetricData"
      Resource  = "*" # PutMetricData has no resource ARNs; the condition limits it
      Condition = { StringEquals = { "cloudwatch:namespace" = "Kvak" } }
    }]
  })
}

resource "aws_cloudwatch_metric_alarm" "scan_heartbeat" {
  alarm_name          = "${var.name}-scan-heartbeat"
  alarm_description   = "Нет свежих обходов или сервер молчит (пульс Kvak/ScanAgeMinutes)"
  namespace           = "Kvak"
  metric_name         = "ScanAgeMinutes"
  statistic           = "Maximum"
  period              = 300
  evaluation_periods  = 3
  comparison_operator = "GreaterThanThreshold"
  threshold           = 150
  treat_missing_data  = "breaching" # no heartbeat = the server, Docker, the DB or the timer is down
  alarm_actions       = [aws_sns_topic.alarms.arn]
  ok_actions          = [aws_sns_topic.alarms.arn]
}

resource "aws_cloudwatch_metric_alarm" "ec2_system" {
  alarm_name          = "${var.name}-ec2-system-check"
  alarm_description   = "EC2: сбой оборудования AWS, инстанс переносится на другой хост"
  namespace           = "AWS/EC2"
  metric_name         = "StatusCheckFailed_System"
  dimensions          = { InstanceId = aws_instance.app.id }
  statistic           = "Maximum"
  period              = 60
  evaluation_periods  = 3
  comparison_operator = "GreaterThanOrEqualToThreshold"
  threshold           = 1
  alarm_actions       = ["arn:aws:automate:${var.region}:ec2:recover", aws_sns_topic.alarms.arn]
  ok_actions          = [aws_sns_topic.alarms.arn]
}

resource "aws_cloudwatch_metric_alarm" "ec2_instance" {
  alarm_name          = "${var.name}-ec2-instance-check"
  alarm_description   = "EC2: сервер завис (instance status check), перезагружается"
  namespace           = "AWS/EC2"
  metric_name         = "StatusCheckFailed_Instance"
  dimensions          = { InstanceId = aws_instance.app.id }
  statistic           = "Maximum"
  period              = 60
  evaluation_periods  = 5
  comparison_operator = "GreaterThanOrEqualToThreshold"
  threshold           = 1
  alarm_actions       = ["arn:aws:automate:${var.region}:ec2:reboot", aws_sns_topic.alarms.arn]
  ok_actions          = [aws_sns_topic.alarms.arn]
}
