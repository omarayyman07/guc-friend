from groq import Groq
from app.config import GROQ_API_KEY


client = Groq(api_key=GROQ_API_KEY)

models = client.models.list()

print("Available models:")
print("=" * 60)

for model in models.data:
    print(model.id)