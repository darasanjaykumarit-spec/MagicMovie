# Movie Magic: Smart Movie Ticket Booking System

A cloud-ready **Flask + boto3** movie ticket booking web application featuring a dark cinematic theater UI, interactive seat selection, user authentication, city & genre filtering, **Amazon DynamoDB** persistence, **Amazon SNS** booking confirmations, and **EC2 + Gunicorn + Nginx** deployment configs.

## Local Quick Start (Windows / macOS / Linux)

1. Activate the virtual environment and run the Flask app (runs in `STORAGE_MODE=local` by default):

```powershell
.\.venv\Scripts\python.exe app.py
```

2. Open `http://127.0.0.1:5000` in your browser.
3. Demo account on the Sign In page: `demo@moviemagic.in` / `Magic@123` (or register a new account).

## Running Tests

```powershell
.\.venv\Scripts\pytest.exe -v
```

## Deploying to Amazon EC2 (DynamoDB + SNS + IAM + Gunicorn + Nginx)

1. **Create an IAM Role** for EC2 using `deploy/iam_policy.json` (least-privilege access to `MovieMagic_*` DynamoDB tables and `MovieMagicBookingConfirmations` SNS topic) and attach it to your EC2 instance.
2. **Provision DynamoDB & SNS** on EC2 (or from a machine with AWS CLI configured):
   ```bash
   python scripts/aws_setup.py
   ```
   Subscribe your email address to the created SNS topic in the AWS Console and confirm the subscription email.
3. **Configure `.env`** in `/opt/movie-magic/.env`:
   ```env
   STORAGE_MODE=aws
   AWS_REGION=us-east-1
   SECRET_KEY=<your-strong-random-key>
   SNS_TOPIC_ARN=<arn-printed-by-aws_setup.py>
   ```
4. **Configure Gunicorn & Nginx**:
   - Copy `deploy/gunicorn.service` to `/etc/systemd/system/movie-magic.service`, enable & start it.
   - Copy `deploy/nginx.conf` to `/etc/nginx/sites-available/movie-magic`, symlink to `sites-enabled`, and reload Nginx.
