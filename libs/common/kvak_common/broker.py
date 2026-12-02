"""Thin RabbitMQ helper on top of aio-pika.

Topology
  scan.company          work queue, one message per company of a run
  scan.company.retry    delay queue: TTL, then dead-letters back to scan.company
  scan.company.dlq      malformed messages
  scan.run.completed    "all companies of a run are finished"
  scan.run.completed.dlq
"""
import asyncio
import logging
from typing import Awaitable, Callable

import aio_pika
from aio_pika.abc import AbstractChannel, AbstractIncomingMessage

from .config import Settings
from .messages import (RUN_COMPLETED_DLQ, RUN_COMPLETED_QUEUE, SCAN_COMPANY_DLQ,
                       SCAN_COMPANY_QUEUE, SCAN_COMPANY_RETRY_QUEUE, InvalidMessage)

log = logging.getLogger("broker")


async def connect(settings: Settings):
    return await aio_pika.connect_robust(settings.rabbitmq_url)


async def declare_topology(channel: AbstractChannel, settings: Settings) -> None:
    """Idempotent. Every service calls it on start, so start order does not matter."""
    await channel.declare_queue(SCAN_COMPANY_DLQ, durable=True)
    await channel.declare_queue(RUN_COMPLETED_DLQ, durable=True)
    await channel.declare_queue(SCAN_COMPANY_QUEUE, durable=True, arguments={
        "x-dead-letter-exchange": "", "x-dead-letter-routing-key": SCAN_COMPANY_DLQ})
    await channel.declare_queue(SCAN_COMPANY_RETRY_QUEUE, durable=True, arguments={
        "x-message-ttl": settings.retry_delay_ms,
        "x-dead-letter-exchange": "", "x-dead-letter-routing-key": SCAN_COMPANY_QUEUE})
    await channel.declare_queue(RUN_COMPLETED_QUEUE, durable=True, arguments={
        "x-dead-letter-exchange": "", "x-dead-letter-routing-key": RUN_COMPLETED_DLQ})


async def publish(channel: AbstractChannel, queue: str, body: bytes) -> None:
    await channel.default_exchange.publish(
        aio_pika.Message(body=body, content_type="application/json",
                         delivery_mode=aio_pika.DeliveryMode.PERSISTENT),
        routing_key=queue,
    )


Handler = Callable[[bytes], Awaitable[None]]


async def start_consumer(channel: AbstractChannel, queue_name: str, handler: Handler, prefetch: int):
    """Ack after the handler returns; InvalidMessage -> DLQ; any other error -> requeue."""
    await channel.set_qos(prefetch_count=prefetch)
    queue = await channel.declare_queue(queue_name, passive=True)

    async def on_message(message: AbstractIncomingMessage) -> None:
        try:
            await handler(message.body)
        except InvalidMessage as e:
            log.error("poison message on %s -> DLQ: %s", queue_name, e)
            await message.reject(requeue=False)
        except Exception:
            log.exception("handler failed on %s, message will be requeued", queue_name)
            await asyncio.sleep(2)   # avoid a hot loop while a dependency (DB) is down
            await message.nack(requeue=True)
        else:
            await message.ack()

    await queue.consume(on_message)
    log.info("consuming %s (prefetch=%s)", queue_name, prefetch)
