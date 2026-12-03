# All four Meridian MCP servers in one image, one port each.
# See main.py for the port map and why they are not published publicly.
FROM python:3.12-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY meridian_data.py identity.py concierge.py reservations.py stay.py events.py main.py ./

USER nobody
EXPOSE 8101 8102 8103 8104
CMD ["python", "main.py"]
